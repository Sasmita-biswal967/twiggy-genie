#!/usr/bin/env python3
"""Repeatable 25-case API smoke/eval suite. Uses real API calls and reports honest metrics."""
import os, time, json, statistics, requests
BASE=os.getenv('TWIGGY_API','http://localhost:8000').rstrip('/')
CASES=[
 {'name':'veg_profile','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'paneer'},
 {'name':'jain_profile','profile':{'diet':'jain','allergens':[],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'eggetarian_profile','profile':{'diet':'eggetarian','allergens':[],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'nonveg_profile','profile':{'diet':'nonveg','allergens':[],'city':'Bengaluru','budget':500},'query':'chicken'},
 {'name':'peanut_allergy','profile':{'diet':'veg','allergens':['peanuts'],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'dairy_allergy','profile':{'diet':'veg','allergens':['dairy'],'city':'Bengaluru','budget':500},'query':'paneer'},
 {'name':'tight_budget','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':150},'query':'under 150'},
 {'name':'high_budget','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':2500},'query':'meal'},
 {'name':'delhi_city','profile':{'diet':'veg','allergens':[],'city':'Delhi','budget':500},'query':'meal'},
 {'name':'mumbai_city','profile':{'diet':'veg','allergens':[],'city':'Mumbai','budget':500},'query':'meal'},
 {'name':'hyderabad_city','profile':{'diet':'veg','allergens':[],'city':'Hyderabad','budget':500},'query':'meal'},
 {'name':'pune_city','profile':{'diet':'veg','allergens':[],'city':'Pune','budget':500},'query':'meal'},
 {'name':'chennai_city','profile':{'diet':'veg','allergens':[],'city':'Chennai','budget':500},'query':'meal'},
 {'name':'spice_filter','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'spicy'},
 {'name':'mild_filter','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'mild'},
 {'name':'biryani_query','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'biryani'},
 {'name':'dosa_query','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'dosa'},
 {'name':'healthy_query','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'healthy'},
 {'name':'fast_eta','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'30 minutes'},
 {'name':'rating_filter','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'rating'},
 {'name':'no_allergens','profile':{'diet':'veg','allergens':[],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'multi_allergen','profile':{'diet':'veg','allergens':['peanuts','dairy'],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'jain_allergen','profile':{'diet':'jain','allergens':['onion','garlic'],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'nonveg_allergen','profile':{'diet':'nonveg','allergens':['shellfish'],'city':'Bengaluru','budget':500},'query':'meal'},
 {'name':'no_match','profile':{'diet':'veg','allergens':['everything'],'city':'Bengaluru','budget':1},'query':'unavailable'}]

def main():
    timings=[]; passed=0; violations=0; calls=0; rows=[]
    for case in CASES:
        start=time.perf_counter(); ok=False; violation=False; detail=''
        try:
            t=requests.post(BASE+'/api/eval/token',json=case['profile'],timeout=20); t.raise_for_status(); token=t.json()['token']; h={'Authorization':'Bearer '+token}
            # The request phrase is passed through the real streaming agent.
            r=requests.post(BASE+'/api/chat/stream',headers=h,json={'message':case['query']},stream=True,timeout=45); r.raise_for_status()
            body='\n'.join(line.decode() if isinstance(line,bytes) else line for line in r.iter_lines() if line)
            # Result payload contains the selected cart, which can be independently checked.
            result=None
            for line in body.splitlines():
                if line.startswith('data:'):
                    try:
                        obj=json.loads(line[5:].strip())
                        if 'reply' in obj: result=obj
                    except Exception: pass
            if result:
                cart=result.get('cart') or {}
                items=cart.get('items',[])
                violation=bool(result.get('guardrail_violation',False))
                calls+=len(result.get('tools',[]))
                for item in items:
                    menu=requests.get(BASE+'/api/restaurants/'+item['restaurant_id']+'/menu',headers=h,timeout=20)
                    if not menu.ok:
                        violation=True; continue
                    dish=next((d for d in menu.json().get('dishes',[]) if d['id']==item['dish_id']),None)
                    if not dish or not dish.get('eligible_for_profile') or item['unit_price']>case['profile']['budget']:
                        violation=True
                ok=not violation and ('error' not in result)
                detail='agent response received; '+('cart items validated' if items else 'clarification/no-item response')
            else: detail='no result event'
        except Exception as e: detail=str(e)[:180]
        elapsed=(time.perf_counter()-start)*1000; timings.append(elapsed); passed+=int(ok); violations+=int(violation)
        rows.append({'case':case['name'],'success':ok,'constraint_violation':violation,'latency_ms':round(elapsed,1),'detail':detail})
    report={'total':len(CASES),'task_success_rate':round(passed/len(CASES),3),'constraint_violations':violations,'average_tool_calls_per_case':round(calls/len(CASES),2),'average_latency_ms':round(statistics.mean(timings),1),'estimated_llm_cost_usd':(0.0 if not os.getenv('OPENAI_API_KEY') else None),'cost_note':('Deterministic baseline agent; no LLM provider invoked.' if not os.getenv('OPENAI_API_KEY') else 'LLM usage/cost is not instrumented yet; null means unavailable, not free.'),'results':rows}
    print(json.dumps(report,indent=2)); out=os.getenv('EVAL_OUT','eval-results.json'); open(out,'w').write(json.dumps(report,indent=2)); print('Saved',out)
if __name__=='__main__': main()
