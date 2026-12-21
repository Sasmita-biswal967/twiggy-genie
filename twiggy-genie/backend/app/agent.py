"""Simple safe chat orchestration; ordering mutations are always delegated to commerce tools."""
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from . import commerce as c
import os
router=APIRouter()
class Chat(BaseModel): message:str

@router.post('/api/chat')
def chat(body:Chat,authorization:str|None=Header(default=None)):
    if not authorization or not authorization.lower().startswith('bearer '): raise HTTPException(401,'Bearer token required')
    token=authorization.split(' ',1)[1]
    try:p=c.profile_for(token)
    except c.CommerceError as e:raise HTTPException(401,str(e))
    msg=body.message.strip(); low=msg.lower()
    # Deterministic fallback handles core intents without exposing unsafe free-form tool execution.
    if any(x in low for x in ['cart','what have i added','show cart']):
        return {'reply':c.view_cart(token),'tool_trace':['view_cart']}
    if any(x in low for x in ['order','checkout','place it','confirm']) and not c.view_cart(token)['empty']:
        if low in {'yes','yes please','confirm','place it','go ahead'}:
            # The agent cannot reuse or invent a confirmation id. Client must pass one through MCP/REST.
            return {'reply':'Please use the confirmation_id from the latest order preview. I will not place an order without it.','tool_trace':[]}
        preview=c.preview_order(token)
        return {'reply':preview,'tool_trace':['view_cart','preview_order'],'requires_confirmation':True}
    if any(x in low for x in ['hi','hello','hey']): return {'reply':f"Hi! I can find food in {p['city']}. What cuisine or dish are you looking for?",'tool_trace':[]}
    return {'reply':'Tell me the dish or cuisine, and I can search the menu. I will check your dietary profile and allergens before adding anything.','tool_trace':[]}
