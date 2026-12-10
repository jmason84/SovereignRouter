set -eu
cd /root/sovereign-router-v05/deploy
python3 - <<'PY'
import json,subprocess
c=json.loads(subprocess.check_output(['docker','inspect','sovereign-router-v05-gateway']))[0]
args=['docker','compose','-p','sovereign-router-v05','-f','docker-compose.v05.yml','-f','docker-compose.override.yml','config','--format','json']
s=json.loads(subprocess.check_output(args))['services']['gateway']
env=dict(v.split('=',1) for v in c['Config']['Env'])
print('gateway environment consistent:', all(str(v)==env.get(k) for k,v in s['environment'].items()))
print('gateway image matches live:', s['image']==c['Config']['Image'])
print('mount targets consistent:', {v['target'] for v in s['volumes']}=={m['Destination'] for m in c['Mounts']})
print('gateway service:',c['Config']['Labels']['com.docker.compose.service'])
PY
