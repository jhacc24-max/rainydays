"""Inline the local dashboard assets for Android or a standalone desktop preview."""
import argparse
import base64
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
web = root / "web"
parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--android", action="store_true")
parser.add_argument("--forecast", type=Path)
args = parser.parse_args()
html = (web / "index.html").read_text()
def inline_js(match):
    source = (web / match[1]).read_text()
    return "<script>" + source.replace("</script", "<\\/script") + "</script>"
def data_uri(path, mime):
    return 'data:' + mime + ';base64,' + base64.b64encode(path.read_bytes()).decode()
html = re.sub(r'<script src="([\w.-]+)"></script>', inline_js, html)
html = re.sub(r'<link rel="stylesheet" href="([\w.-]+)">', lambda m:'<style>'+(web/m[1]).read_text()+'</style>', html)
html = html.replace('src="art/costa.webp"', 'src="'+data_uri(web/'art/costa.webp','image/webp')+'"')
html = re.sub(r'<link rel="(?:manifest|apple-touch-icon)"[^>]+>', '', html)
html = html.replace('href="icons/icon-192.png"','href="'+data_uri(web/'icons/icon-192.png','image/png')+'"')
bootstrap = 'window.RAIN_PACKAGED=true;'
official = json.loads((web / 'senamhi.json').read_text(encoding='utf-8'))
bootstrap += 'window.RAIN_SENAMHI=' + json.dumps(official).replace('<', '\\u003c') + ';'
if args.forecast:
    snapshot=json.loads(args.forecast.read_text())
    if snapshot.get('alertSchema')==1:
        bootstrap+='window.RAIN_SNAPSHOT='+json.dumps(snapshot, separators=(',',':')).replace('<','\\u003c')+';'
html = html.replace('</head>','<script>'+bootstrap+'</script></head>')
if args.android:
    html = re.sub(r'<a class="apk-download".*?</a>', '', html)
else:
    html=html.replace('href="Rainydays.apk" download','href="'+data_uri(web/'Rainydays.apk','application/vnd.android.package-archive')+'" download="Rainydays.apk"')
args.output.parent.mkdir(parents=True,exist_ok=True)
args.output.write_text(html)
