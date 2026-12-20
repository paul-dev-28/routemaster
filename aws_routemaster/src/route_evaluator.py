import html
import json
import os
import time
import urllib.request
import boto3

table=boto3.resource("dynamodb").Table(os.environ["WATCHES_TABLE"])
TOPIC_ARN=os.environ["ALERTS_TOPIC_ARN"]
RAILRADAR_KEY=os.environ.get("RAILRADAR_API_KEY","")
SES_FROM=os.environ.get("SES_FROM_EMAIL","").strip()
SES_TO=os.environ.get("SES_TO_EMAIL","").strip()
APP_URL=os.environ.get("APP_URL","").strip()
sns=boto3.client("sns")
ses=boto3.client("ses")
RANK={"SAFE":0,"AT_RISK":1,"MISSED":2}
BADGE={"MISSED":("#dc2626","#fef2f2","#991b1b"),"AT_RISK":("#d97706","#fffbeb","#92400e"),"SAFE":("#059669","#ecfdf5","#065f46")}

STATION_INTERCHANGE_MIN={
    "HWH":25,"SDAH":22,"NDLS":25,"DLI":22,"CNB":20,"BSB":18,"DDU":18,
    "PNBE":20,"ASN":15,"DHN":16,"BRR":12,"KGP":18,"CSMT":25,"MAS":22,
    "SBC":20,"AGC":18,"LKO":20
}
DEFAULT_INTERCHANGE_MIN=15

def station_buffer_min(junction,user_buf):
    code=(junction or "").strip().upper()
    smin=STATION_INTERCHANGE_MIN.get(code,DEFAULT_INTERCHANGE_MIN)
    if user_buf is None or int(user_buf)<=0:
        return smin
    return max(int(user_buf),smin)

def staleness_info(last_live_epoch,now,sim_stale_min=None):
    if sim_stale_min is not None:
        age=max(0,int(sim_stale_min))
    elif not last_live_epoch:
        return {"age_min":None,"confidence":"LOW","extra_min":10,"reason":"no_live_update"}
    else:
        age=max(0,int((now-int(last_live_epoch))//60))
    if age<=15:
        return {"age_min":age,"confidence":"HIGH","extra_min":0,"reason":"fresh"}
    if age<=30:
        return {"age_min":age,"confidence":"MEDIUM","extra_min":5,"reason":"aging"}
    return {"age_min":age,"confidence":"LOW","extra_min":15,"reason":"stale"}

def fetch_visibility_m(lat,lon):
    url=f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=visibility,temperature_2m"
    try:
        with urllib.request.urlopen(url,timeout=6) as r:
            vis=json.loads(r.read().decode("utf-8")).get("current",{}).get("visibility")
            return float(vis) if vis is not None else None
    except Exception:
        return None

def fetch_delay_min(train_no,station_code):
    if not RAILRADAR_KEY:
        return None
    req=urllib.request.Request(f"https://api.railradar.in/v1/stations/{station_code}/live?hours=4",headers={"x-api-key":RAILRADAR_KEY})
    try:
        with urllib.request.urlopen(req,timeout=6) as r:
            payload=json.loads(r.read().decode("utf-8"))
            rows=payload.get("data",payload) if isinstance(payload,dict) else payload
            for row in rows if isinstance(rows,list) else []:
                tno=str((row.get("train") or {}).get("number",row.get("train_number","")))
                if tno==str(train_no):
                    live=row.get("live") or {}
                    return int(live.get("delay_min",row.get("delay_min",0)) or 0)
    except Exception:
        return None
    return None

def classify_risk(eff_buffer_min,leg1_delay,leg2_delay,visibility_m):
    penalty=0
    fog_status="UNKNOWN"
    if visibility_m is not None:
        if visibility_m<200:
            penalty=15
            fog_status="DENSE_FOG"
        elif visibility_m<500:
            penalty=8
            fog_status="MODERATE_FOG"
        else:
            fog_status="CLEAR"
    slack=eff_buffer_min-leg1_delay+leg2_delay-penalty
    if slack<0:
        return "MISSED",slack,fog_status
    if slack<=15:
        return "AT_RISK",slack,fog_status
    return "SAFE",slack,fog_status

def adaptive_interval(base_interval,state,visibility_m,leg1_delay,confidence):
    if state in ("AT_RISK","MISSED") or confidence=="LOW":
        return 5
    if (visibility_m is None or visibility_m>=1000) and leg1_delay==0:
        return max(base_interval,25)
    return base_interval

def should_alert(prev_state,new_state,prev_delay,new_delay,last_alert,now):
    if RANK[new_state]>RANK[prev_state]:
        return True,"STATE_ESCALATION"
    if new_state in ("AT_RISK","MISSED") and (new_delay-prev_delay)>=15 and (now-last_alert)>=900:
        return True,"DELAY_JUMP_15M"
    return False,"DEDUP_SKIPPED"

def build_alert_html(state,w,d1,d2,slack,eff_buf,base_buf,stale,age_txt,fog_status,vis,reason):
    accent,pill_bg,pill_fg=BADGE.get(state,BADGE["SAFE"])
    jnc=html.escape(str(w["junction"]),quote=True)
    t1=html.escape(str(w["leg1_train"]),quote=True)
    t2=html.escape(str(w["leg2_train"]),quote=True)
    nxt_opt=html.escape(str(w.get("next_option","Check station board")),quote=True)
    fog_lbl=html.escape(str(fog_status).replace("_"," "),quote=True)
    vis_txt=f"{int(vis)} m" if vis is not None else "N/A"
    conf_txt=html.escape(f"{stale['confidence']} ({age_txt})",quote=True)
    rsn_txt=html.escape(str(reason).replace("_"," "),quote=True)
    slack_txt=f"+{slack}m" if slack>0 else f"{slack}m"
    cta=""
    if APP_URL.startswith(("https://","http://")):
        url=html.escape(APP_URL,quote=True)
        cta=f'<tr><td style="padding:4px 24px 24px 24px;"><a href="{url}" style="display:inline-block;background:{accent};color:#ffffff;text-decoration:none;font-size:14px;font-weight:600;padding:10px 18px;border-radius:6px;">Open Routemaster</a></td></tr>'
    return (
        '<!DOCTYPE html><html><body style="margin:0;padding:24px;background:#f4f6f8;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Arial,sans-serif;color:#111827;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:540px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;">'
        f'<tr><td style="height:5px;background:{accent};line-height:5px;font-size:0;">&nbsp;</td></tr>'
        '<tr><td style="padding:20px 24px 8px 24px;">'
        f'<span style="display:inline-block;background:{pill_bg};color:{pill_fg};font-size:11px;font-weight:700;letter-spacing:0.6px;padding:4px 10px;border-radius:999px;">{state.replace("_"," ")}</span>'
        f'<h1 style="margin:12px 0 4px 0;font-size:20px;font-weight:700;color:#111827;">{t1} &rarr; {t2} at {jnc}</h1>'
        f'<p style="margin:0;font-size:13px;color:#6b7280;">Trigger: {rsn_txt}</p>'
        '</td></tr>'
        '<tr><td style="padding:16px 24px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:separate;border-spacing:8px 8px;margin:-8px;">'
        '<tr>'
        f'<td width="50%" style="background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px;"><div style="font-size:11px;color:#6b7280;text-transform:uppercase;">Leg 1 Delay</div><div style="font-size:18px;font-weight:700;margin-top:4px;">+{d1}m</div></td>'
        f'<td width="50%" style="background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px;"><div style="font-size:11px;color:#6b7280;text-transform:uppercase;">Leg 2 Delay</div><div style="font-size:18px;font-weight:700;margin-top:4px;">+{d2}m</div></td>'
        '</tr><tr>'
        f'<td width="50%" style="background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px;"><div style="font-size:11px;color:#6b7280;text-transform:uppercase;">Effective Slack</div><div style="font-size:18px;font-weight:700;color:{accent};margin-top:4px;">{slack_txt}</div></td>'
        f'<td width="50%" style="background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;padding:12px;"><div style="font-size:11px;color:#6b7280;text-transform:uppercase;">Buffer</div><div style="font-size:18px;font-weight:700;margin-top:4px;">{eff_buf}m</div><div style="font-size:11px;color:#6b7280;margin-top:2px;">base {base_buf}m + stale {stale["extra_min"]}m</div></td>'
        '</tr></table></td></tr>'
        '<tr><td style="padding:4px 24px 16px 24px;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="font-size:13px;border-top:1px solid #e5e7eb;">'
        f'<tr><td style="padding:10px 0;color:#6b7280;border-bottom:1px solid #f3f4f6;">Weather &amp; Visibility</td><td align="right" style="padding:10px 0;font-weight:600;border-bottom:1px solid #f3f4f6;">{fog_lbl} ({vis_txt})</td></tr>'
        f'<tr><td style="padding:10px 0;color:#6b7280;border-bottom:1px solid #f3f4f6;">GPS Confidence</td><td align="right" style="padding:10px 0;font-weight:600;border-bottom:1px solid #f3f4f6;">{conf_txt}</td></tr>'
        f'<tr><td style="padding:10px 0;color:#6b7280;">Next Option</td><td align="right" style="padding:10px 0;font-weight:700;color:#111827;">{nxt_opt}</td></tr>'
        '</table></td></tr>'
        f'{cta}'
        '<tr><td style="padding:12px 24px;background:#f9fafb;border-top:1px solid #e5e7eb;font-size:11px;color:#6b7280;">Routemaster automated connection alert. Confirm platform changes and TDR rules via official railway channels.</td></tr>'
        '</table></body></html>'
    )

def handler(event,context):
    now=int(time.time())
    force=bool(event.get("force",False))
    sim_leg1=event.get("simulated_leg1_delay_min")
    sim_leg2=event.get("simulated_leg2_delay_min")
    sim_vis=event.get("simulated_visibility_m")
    sim_stale=event.get("simulated_stale_min")
    results=[]
    for w in table.scan().get("Items",[]):
        if w.get("status")!="ACTIVE":
            continue
        expires=int(w.get("expires_epoch",0))
        if expires and now>=expires:
            table.update_item(
                Key={"watch_id":w["watch_id"]},
                UpdateExpression="SET #st=:st,updated_epoch=:u",
                ExpressionAttributeNames={"#st":"status"},
                ExpressionAttributeValues={":st":"EXPIRED",":u":now}
            )
            results.append({"watch_id":w["watch_id"],"action":"EXPIRED"})
            continue
        if not force and int(w.get("next_check_epoch",0))>now:
            results.append({"watch_id":w["watch_id"],"action":"NOT_DUE"})
            continue
        vis=float(sim_vis) if sim_vis is not None else fetch_visibility_m(w.get("junction_lat","23.6889"),w.get("junction_lon","86.9661"))
        last_live=int(w.get("last_live_epoch",0))
        if sim_leg1 is not None:
            d1=int(sim_leg1)
            live_ok=True
        else:
            fetched1=fetch_delay_min(w["leg1_train"],w["junction"])
            live_ok=fetched1 is not None
            d1=fetched1 if live_ok else int(w.get("last_delay_min",0))
        if sim_leg2 is not None:
            d2=int(sim_leg2)
        else:
            fetched2=fetch_delay_min(w["leg2_train"],w["junction"])
            d2=fetched2 if fetched2 is not None else int(w.get("last_leg2_delay_min",0))
        if live_ok and sim_stale is None:
            last_live=now
        stale=staleness_info(last_live,now,sim_stale)
        base_buf=station_buffer_min(w["junction"],w.get("buffer_min",40))
        eff_buf=base_buf+stale["extra_min"]
        new_state,slack,fog_status=classify_risk(eff_buf,d1,d2,vis)
        send,reason=should_alert(w.get("last_state","SAFE"),new_state,int(w.get("last_delay_min",0)),d1,int(w.get("last_alert_epoch",0)),now)
        last_alert=int(w.get("last_alert_epoch",0))
        if send:
            age_txt=f"{stale['age_min']}m old" if stale["age_min"] is not None else "no live feed"
            vis_txt=f"{int(vis)}m" if vis is not None else "N/A"
            subject=f"Routemaster [{new_state}] {w['junction']} ({w['leg1_train']} -> {w['leg2_train']})"
            msg=(
                f"Routemaster [{new_state}] at {w['junction']}\n"
                f"Leg 1 ({w['leg1_train']}): +{d1}m | Leg 2 ({w['leg2_train']}): +{d2}m\n"
                f"Effective slack: {slack}m | Buffer: {eff_buf}m (base {base_buf}m + stale {stale['extra_min']}m)\n"
                f"Confidence: {stale['confidence']} ({age_txt}) | Weather: {fog_status} ({vis_txt})\n"
                f"Next option: {w.get('next_option','Check station board')}"
            )
            recipient=(w.get("email") or SES_TO).strip()
            sent_email=False
            if SES_FROM and recipient:
                try:
                    html_body=build_alert_html(new_state,w,d1,d2,slack,eff_buf,base_buf,stale,age_txt,fog_status,vis,reason)
                    ses.send_email(
                        Source=f"Routemaster Alerts <{SES_FROM}>",
                        Destination={"ToAddresses":[recipient]},
                        Message={
                            "Subject":{"Data":subject,"Charset":"UTF-8"},
                            "Body":{
                                "Text":{"Data":msg,"Charset":"UTF-8"},
                                "Html":{"Data":html_body,"Charset":"UTF-8"},
                            },
                        },
                    )
                    sent_email=True
                except Exception as err:
                    print(f"SES failed, falling back to SNS: {err}")
            if not sent_email:
                sns.publish(TopicArn=TOPIC_ARN,Subject=subject,Message=msg)
            phone=w.get("phone","")
            if phone.startswith("+"):
                try:
                    sns.publish(PhoneNumber=phone,Message=msg)
                except Exception as err:
                    print(f"SMS skipped for {phone}: {err}")
            last_alert=now
        nxt=adaptive_interval(int(w.get("poll_interval_min",15)),new_state,vis,d1,stale["confidence"])
        new_status="COMPLETED" if new_state=="MISSED" else "ACTIVE"
        exp_epoch=expires if expires else now+12*3600
        table.update_item(
            Key={"watch_id":w["watch_id"]},
            UpdateExpression="SET #st=:st,expires_epoch=:ex,last_state=:s,last_delay_min=:d1,last_leg2_delay_min=:d2,last_fog_status=:f,last_alert_epoch=:a,last_live_epoch=:ll,confidence=:cf,effective_buffer_min=:eb,poll_interval_min=:pi,next_check_epoch=:nc,updated_epoch=:u",
            ExpressionAttributeNames={"#st":"status"},
            ExpressionAttributeValues={":st":new_status,":ex":exp_epoch,":s":new_state,":d1":d1,":d2":d2,":f":fog_status,":a":last_alert,":ll":last_live,":cf":stale["confidence"],":eb":eff_buf,":pi":nxt,":nc":now+nxt*60,":u":now}
        )
        results.append({"watch_id":w["watch_id"],"status":new_status,"state":new_state,"effective_slack_min":slack,"effective_buffer_min":eff_buf,"confidence":stale["confidence"],"gps_age_min":stale["age_min"],"weather":fog_status,"alert_sent":send,"reason":reason,"next_interval_min":nxt})
    print(json.dumps({"evaluated":results}))
    return {"statusCode":200,"evaluated":results}
