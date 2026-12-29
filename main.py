import os
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.contacts import SearchRequest

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION_STRING = os.environ["SESSION_STRING"]

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

@app.on_event("startup")
async def startup():
    await client.connect()

@app.get("/")
async def home():
    return {"status": "ok", "message": "Telegram Search API is running"}

@app.get("/search")
async def search(q: str = Query(...)):
    if not client.is_connected():
        await client.connect()
    
    result = await client(SearchRequest(q=q, limit=20))
    
    results = []
    for chat in result.chats:
        username = getattr(chat, "username", None)
        results.append({
            "title": getattr(chat, "title", "Unknown"),
            "username": username,
            "participants": getattr(chat, "participants_count", None),
            "type": type(chat).__name__,
            "link": f"https://t.me/{username}" if username else None
        })
    
    # Also add users found
    for user in result.users:
        username = getattr(user, "username", None)
        if username:
            results.append({
                "title": f"{user.first_name or ''} {user.last_name or ''}".strip(),
                "username": username,
                "participants": None,
                "type": "User",
                "link": f"https://t.me/{username}"
            })
            
    return {"results": results}
