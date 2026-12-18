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

def classify_risk(buffer_min,leg1_delay,leg2_delay,visibility_m):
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
    slack=buffer_min-leg1_delay+leg2_delay-penalty
    if slack<0:
        return "MISSED",slack,fog_status
    if slack<=15:
        return "AT_RISK",slack,fog_status
    return "SAFE",slack,fog_status

def adaptive_interval(base_interval,state,visibility_m,leg1_delay):
    if state in ("AT_RISK","MISSED"):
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
    results=[]
    for w in table.scan().get("Items",[]):
        if w.get("status")!="ACTIVE":
            continue
        if not force and int(w.get("next_check_epoch",0))>now:
            results.append({"watch_id":w["watch_id"],"action":"NOT_DUE"})
            continue
        vis=float(sim_vis) if sim_vis is not None else fetch_visibility_m(w.get("junction_lat","23.6889"),w.get("junction_lon","86.9661"))
        d1=int(sim_leg1) if sim_leg1 is not None else (fetch_delay_min(w["leg1_train"],w["junction"]) or int(w.get("last_delay_min",0)))
        d2=int(sim_leg2) if sim_leg2 is not None else (fetch_delay_min(w["leg2_train"],w["junction"]) or int(w.get("last_leg2_delay_min",0)))
        new_state,slack,fog_status=classify_risk(int(w.get("buffer_min",40)),d1,d2,vis)
        send,reason=should_alert(w.get("last_state","SAFE"),new_state,int(w.get("last_delay_min",0)),d1,int(w.get("last_alert_epoch",0)),now)
        last_alert=int(w.get("last_alert_epoch",0))
        if send:
            msg=(
                f"Routemaster [{new_state}] at {w['junction']}\n"
                f"Leg 1 ({w['leg1_train']}): +{d1}m | Leg 2 ({w['leg2_train']}): +{d2}m\n"
                f"Effective slack: {slack}m | Weather: {fog_status}\n"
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
        nxt=adaptive_interval(int(w.get("poll_interval_min",15)),new_state,vis,d1)
        table.update_item(
            Key={"watch_id":w["watch_id"]},
            UpdateExpression="SET last_state=:s,last_delay_min=:d1,last_leg2_delay_min=:d2,last_fog_status=:f,last_alert_epoch=:a,poll_interval_min=:pi,next_check_epoch=:nc,updated_epoch=:u",
            ExpressionAttributeValues={":s":new_state,":d1":d1,":d2":d2,":f":fog_status,":a":last_alert,":pi":nxt,":nc":now+nxt*60,":u":now}
        )
        results.append({"watch_id":w["watch_id"],"state":new_state,"effective_slack_min":slack,"weather":fog_status,"alert_sent":send,"reason":reason,"next_interval_min":nxt})
    print(json.dumps({"evaluated":results}))
    return {"statusCode":200,"evaluated":results}

