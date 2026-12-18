import json
import os
import time
import uuid
import boto3

table=boto3.resource("dynamodb").Table(os.environ["WATCHES_TABLE"])

def resp(status,body):
    return {"statusCode":status,"headers":{"Content-Type":"application/json","Access-Control-Allow-Origin":"*"},"body":json.dumps(body,default=str)}

def compute_interval(distance_km,buffer_min):
    if distance_km<250 or buffer_min<45:
        return 5
    if distance_km<600:
        return 15
    return 25

def handler(event,context):
    method=event.get("requestContext",{}).get("http",{}).get("method","")
    params=event.get("pathParameters") or {}
    if method=="POST":
        try:
            data=json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return resp(400,{"error":"Invalid JSON body"})
        missing=[k for k in ("leg1_train","leg2_train","junction") if not data.get(k)]
        if missing:
            return resp(400,{"error":f"Missing fields: {', '.join(missing)}"})
        now=int(time.time())
        distance_km=int(data.get("distance_km",300))
        buffer_min=int(data.get("buffer_min",40))
        interval=compute_interval(distance_km,buffer_min)
        item={
            "watch_id":str(uuid.uuid4())[:8],
            "leg1_train":str(data["leg1_train"]).strip(),
            "leg2_train":str(data["leg2_train"]).strip(),
            "junction":str(data["junction"]).strip().upper(),
            "junction_lat":str(data.get("junction_lat","23.6889")),
            "junction_lon":str(data.get("junction_lon","86.9661")),
            "distance_km":distance_km,
            "buffer_min":buffer_min,
            "phone":str(data.get("phone","")).strip(),
            "next_option":str(data.get("next_option","Check station board")),
            "poll_interval_min":interval,
            "next_check_epoch":now,
            "last_state":"SAFE",
            "last_delay_min":0,
            "last_leg2_delay_min":0,
            "last_alert_epoch":0,
            "status":"ACTIVE",
            "created_epoch":now,
            "ttl_epoch":now+86400*3,
        }
        table.put_item(Item=item)
        return resp(201,{"watch":item})
    if method=="GET":
        items=sorted(table.scan().get("Items",[]),key=lambda x:int(x.get("created_epoch",0)),reverse=True)
        return resp(200,{"watches":items,"count":len(items)})
    if method=="DELETE":
        wid=params.get("watch_id")
        if not wid:
            return resp(400,{"error":"watch_id required"})
        table.delete_item(Key={"watch_id":wid})
        return resp(200,{"deleted":wid})
    return resp(405,{"error":f"Unsupported method {method}"})
