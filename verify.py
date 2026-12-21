"""Start a disposable local server, run MCP integration and real dataset evals."""
import os,sys,tempfile,subprocess,time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as temp:
    env={**os.environ,'DB_PATH':str(Path(temp)/'verify.sqlite3'),'PORT':'8765','INTERNAL_MCP_URL':'http://127.0.0.1:8765/mcp','TEST_BASE_URL':'http://127.0.0.1:8765'}
    # Force local planner for reproducible offline verification unless explicitly requested.
    if '--llm' not in sys.argv:env.update(LLM_API_KEY='',LLM_MODEL='')
    with open(ROOT/'verification_server.log','w') as log:
        server=subprocess.Popen([sys.executable,'run.py'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(trust_env=False) as client:
                for i in range(60):
                    try:
                        if client.get(env['TEST_BASE_URL']+'/api/health').status_code==200:break
                    except httpx.HTTPError:time.sleep(.25)
                else:raise RuntimeError('Server did not start; inspect verification_server.log')
            subprocess.run([sys.executable,'tests/integration.py'],env=env,cwd=ROOT,check=True)
            subprocess.run([sys.executable,'evals.py','--base-url',env['TEST_BASE_URL'],'--output','eval_results_llm.json' if '--llm' in sys.argv else 'eval_results.json'],env=env,cwd=ROOT,check=True)
        finally:server.terminate();server.wait(timeout=10)
