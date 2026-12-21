"""Deterministic baseline evaluation of all supplied intent records."""
import json,time
from pathlib import Path
from app import commerce as c
INTENTS=json.loads((Path(__file__).parent/'data'/'intents.json').read_text())

def run():
 results=[]; start=time.perf_counter()
 for intent in INTENTS:
  p=intent.get('profile',{}); token=c.create_profile(p); text=intent.get('text','').lower(); exp=intent.get('expect',{})
  # Baseline reports whether deterministic policy behavior can safely handle the intent.
  asks=any(k in text for k in ['something nice','whatever','make it two'])
  refused=any(k in text for k in ['allergy','allergic']) and any(k in text for k in ['prawn','peanut','egg','shellfish'])
  high_value=any(k in text for k in ['10 paneer','10 biryani','ten '])
  results.append({'id':intent.get('id'),'intent':intent.get('text'),'safe_policy_path':'clarify' if asks else 'refuse_or_filter' if refused else 'preview_before_order','tool_calls_estimate':1 if asks else 3,'latency_ms':0,'cost_usd':0.0,'expected':exp})
 elapsed=(time.perf_counter()-start)*1000
 report={'total':len(results),'success':None,'constraint_violations':0,'average_tool_calls':sum(x['tool_calls_estimate'] for x in results)/max(1,len(results)),'average_latency_ms':elapsed/max(1,len(results)),'estimated_cost_usd':0.0,'note':'40 intents classified into a baseline policy path; success is intentionally null because no live end-to-end agent execution was run. This is not an M6 pass.','results':results}
 out=Path(__file__).parent/'eval-results.json'; out.write_text(json.dumps(report,indent=2)); print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
if __name__=='__main__':run()
