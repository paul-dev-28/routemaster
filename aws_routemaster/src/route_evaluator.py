import json
import os
import time
import urllib.request
import boto3

table=boto3.resource("dynamodb").Table(os.environ["WATCHES_TABLE"])
TOPIC_ARN=os.environ["ALERTS_TOPIC_ARN"]
RAILRADAR_KEY=os.environ.get("RAILRADAR_API_KEY","")
sns=boto3.client("sns")
RANK={"SAFE":0,"AT_RISK":1,"MISSED":2}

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
            msg=(
                f"Routemaster [{new_state}] at {w['junction']}\n"
                f"Leg 1 ({w['leg1_train']}): +{d1}m | Leg 2 ({w['leg2_train']}): +{d2}m\n"
                f"Effective slack: {slack}m | Buffer: {eff_buf}m (base {base_buf}m + stale {stale['extra_min']}m)\n"
                f"Confidence: {stale['confidence']} ({age_txt}) | Weather: {fog_status}\n"
                f"Next option: {w.get('next_option','Check station board')}"
            )
            sns.publish(TopicArn=TOPIC_ARN,Subject=f"Routemaster [{new_state}] {w['junction']} ({w['leg1_train']} -> {w['leg2_train']})",Message=msg)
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
