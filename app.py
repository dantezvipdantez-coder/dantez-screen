import os, json, re, uuid, socket, hashlib, platform, urllib.request, urllib.error, base64, hmac, secrets
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote, urlencode

HOST = "127.0.0.1"
PORT = 8765
INVITATIONS = {}

DATA_DIR = os.path.expanduser("~/dantez_data")
EVENTS_FILE = os.path.join(DATA_DIR, "events.json")
os.makedirs(DATA_DIR, exist_ok=True)

INVITATIONS_FILE = os.path.join(DATA_DIR, "invitations.json")

def save_invitations():
    tmp = INVITATIONS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(INVITATIONS, f, ensure_ascii=False, indent=2)
    os.replace(tmp, INVITATIONS_FILE)

def load_invitations():
    try:
        with open(INVITATIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

INVITATIONS.update(load_invitations())

def get_invitation(token):
    item = INVITATIONS.get(token)
    if not item:
        return None
    try:
        expiry = datetime.fromisoformat(item["expires_at"])
    except (KeyError, TypeError, ValueError):
        try:
            expiry = datetime.fromisoformat(item["created"]) + timedelta(hours=24)
        except (KeyError, TypeError, ValueError):
            item["status"] = "Истекло"
            save_invitations()
            return None
        item["expires_at"] = expiry.isoformat(timespec="seconds")
        save_invitations()
    if datetime.now() >= expiry:
        item["status"] = "Истекло"
        save_invitations()
        return None
    return item

def load_events():
    try:
        with open(EVENTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []

def save_event(message):
    events = load_events()
    events.insert(0, {
        "время": datetime.now().isoformat(timespec="seconds"),
        "событие": str(message)[:500]
    })
    with open(EVENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(events[:500], f, ensure_ascii=False, indent=2)




def fetch_json(url, timeout=12):
    req = urllib.request.Request(
        url, headers={"User-Agent": "DANTEZ-CYBER-CORE/1.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read(1500000).decode("utf-8"))



def read_secret(name):
    path = os.path.expanduser("~/.config/dantez/secrets.env")
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return os.environ.get(name, "").strip()


def serper_search(query):
    key = read_secret("SERPER_API_KEY")
    if not key:
        raise RuntimeError("Не настроен ключ Serper API.")

    body = json.dumps(
        {"q": query, "num": 10, "gl": "ua", "hl": "ru"},
        ensure_ascii=False
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://google.serper.dev/search",
        data=body,
        headers={
            "X-API-KEY": key,
            "Content-Type": "application/json",
            "User-Agent": "DANTEZ-CYBER-CORE/1.0"
        },
        method="POST"
    )

    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read(1500000).decode("utf-8"))



def analyze_public_news(query):
    query = " ".join(query.strip().split())

    if len(query) < 2 or len(query) > 120:
        raise ValueError("Введите запрос длиной от 2 до 120 символов.")

    allowed = ("тема:", "организация:", "домен:", "фио:")
    prefix = next((x for x in allowed if query.lower().startswith(x)), None)

    if not prefix:
        raise ValueError(
            "Укажите тип запроса: тема:, организация:, домен: или фио:. "
            "Пример: тема: кибербезопасность"
        )

    search_query = query[len(prefix):].strip()
    if len(search_query) < 2:
        raise ValueError("После префикса укажите поисковый запрос.")

    results = []
    statuses = {}
    errors = []

    # Google Search через Serper
    try:
        data = serper_search(search_query)
        count = 0

        for item in data.get("organic", [])[:10]:
            link = item.get("link", "")
            parsed = urlparse(link)

            if parsed.scheme not in ("https", "http") or not parsed.netloc:
                continue

            results.append({
                "заголовок": item.get("title", "Без заголовка"),
                "источник": "Google / " + item.get("source", "Serper"),
                "дата": item.get("date", "Не указана"),
                "язык": "Не указан",
                "страна источника": "Не указана",
                "ссылка": link,
                "описание": item.get("snippet", "")
            })
            count += 1

        statuses["Google / Serper"] = {
            "статус": "ok",
            "результатов": count
        }
    except Exception as e:
        message = str(e)[:180]
        errors.append("Google / Serper: " + message)
        statuses["Google / Serper"] = {
            "статус": "error",
            "результатов": 0,
            "ошибка": message
        }

    # GDELT DOC 2.0
    try:
        params = {
            "query": search_query,
            "mode": "ArtList",
            "format": "json",
            "maxrecords": 10,
            "timespan": "3months",
            "sort": "datedesc"
        }

        url = (
            "https://api.gdeltproject.org/api/v2/doc/doc?"
            + urlencode(params)
        )
        data = fetch_json(url, timeout=20)
        count = 0

        for item in data.get("articles", [])[:10]:
            link = item.get("url", "")
            parsed = urlparse(link)

            if parsed.scheme not in ("https", "http") or not parsed.netloc:
                continue

            results.append({
                "заголовок": item.get("title", "Без заголовка"),
                "источник": item.get("domain", "GDELT"),
                "дата": item.get("seendate", "Не указана"),
                "язык": item.get("language", "Не указан"),
                "страна источника": item.get("sourcecountry", "Не указана"),
                "ссылка": link,
                "описание": ""
            })
            count += 1

        statuses["GDELT DOC 2.0"] = {
            "статус": "ok",
            "результатов": count
        }
    except Exception as e:
        message = str(e)[:180]
        errors.append("GDELT DOC 2.0: " + message)
        statuses["GDELT DOC 2.0"] = {
            "статус": "error",
            "результатов": 0,
            "ошибка": message
        }

    if not any(v["статус"] == "ok" for v in statuses.values()):
        raise RuntimeError("Все поисковые источники недоступны: " + "; ".join(errors))

    # Удаление повторяющихся ссылок
    unique = []
    seen = set()

    for item in results:
        link = item["ссылка"].rstrip("/")
        if link not in seen:
            seen.add(link)
            unique.append(item)

    return {
        "запрос": query,
        "время анализа": datetime.now().isoformat(timespec="seconds"),
        "источник данных": " + ".join(
            name for name, status in statuses.items()
            if status["статус"] == "ok"
        ),
        "статусы источников": statuses,
        "ошибки источников": errors,
        "период": "GDELT: последние 3 месяца; Google: текущая выдача",
        "количество": len(unique),
        "публикации": unique[:20],
        "примечание": (
            "Результаты относятся к публичным материалам по теме, "
            "организации или домену. Совпадения не являются "
            "подтверждением достоверности публикаций."
        )
    }

HTML = r"""
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#030604">
<title>DANTEZ CYBER CORE</title>
<style>
:root {
 --g:#39ff14; --y:#d7ff00; --bg:#030604;
 --panel:#08110a; --line:#245b20; --muted:#83a77d;
}
*{box-sizing:border-box}
body {
 margin:0;background:var(--bg);color:#e1ffe0;
 font-family:monospace;overflow-x:hidden;
 background-image:linear-gradient(#39ff1408 1px,transparent 1px),
 linear-gradient(90deg,#39ff1408 1px,transparent 1px);
 background-size:30px 30px;
}
body:before {
 content:"";position:fixed;inset:0;pointer-events:none;z-index:5;
 background:repeating-linear-gradient(transparent 0 3px,#39ff1409 4px);
 animation:scan 8s linear infinite;
}
@keyframes scan {from{transform:translateY(-30px)}to{transform:translateY(30px)}}
header {
 padding:17px;border-bottom:1px solid var(--g);
 background:#050b06ed;position:sticky;top:0;z-index:10;
 box-shadow:0 0 22px #39ff1430;
}
.brand{font-size:19px;font-weight:bold;color:var(--g);letter-spacing:2px}
.sub{font-size:10px;color:var(--muted);margin-top:5px}
.status{float:right;color:var(--g);font-size:10px}
main{max-width:1000px;margin:auto;padding:15px}
.core {
 border:1px solid var(--g);border-radius:15px;padding:20px;
 background:radial-gradient(circle,#16331a,#050a06 68%);
 text-align:center;box-shadow:0 0 25px #39ff1425;
}
.orb {
 width:145px;height:145px;margin:10px auto 15px;border-radius:50%;
 border:2px solid var(--g);position:relative;
 box-shadow:0 0 15px var(--g),inset 0 0 20px #39ff1470;
 animation:pulse 2.5s infinite;
}
.orb:before,.orb:after {
 content:"";position:absolute;inset:12px;border:2px dashed var(--y);
 border-radius:50%;animation:spin 8s linear infinite;
}
.orb:after{inset:27px;border-style:solid;animation-direction:reverse;animation-duration:5s}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes pulse{50%{box-shadow:0 0 35px var(--g),inset 0 0 30px #39ff1490}}
h1{font-size:20px;color:var(--g);letter-spacing:2px}
.small{font-size:11px;color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:15px}
.card {
 border:1px solid var(--line);border-radius:10px;padding:14px;
 background:linear-gradient(140deg,#0b180d,#050906);
 min-height:95px;position:relative;overflow:hidden;
 box-shadow:0 0 8px #39ff1410;transition:.2s;
}
.card:after {
 content:"";position:absolute;inset:-2px;border:1px solid transparent;
 border-radius:10px;pointer-events:none;
}
.card:hover{border-color:var(--g);box-shadow:0 0 18px #39ff1460;transform:translateY(-2px)}
.card b{color:var(--g);font-size:12px}
.card p{font-size:10px;color:var(--muted);line-height:1.5}
.icon{font-size:22px;color:var(--y);margin-bottom:9px}
section.panel {
 margin-top:15px;border:1px solid var(--line);border-radius:10px;
 background:#071009;padding:15px;box-shadow:0 0 15px #39ff1410;
}
h2{font-size:14px;color:var(--g);margin:0 0 12px}
input,textarea,button {
 width:100%;padding:12px;margin:5px 0;background:#020603;
 border:1px solid #34742a;border-radius:6px;color:#e1ffe0;
 font-family:monospace;font-size:13px;
}
textarea{min-height:90px;resize:vertical}
button {
 background:linear-gradient(90deg,#123d10,#244900);
 border-color:var(--g);color:var(--y);font-weight:bold;
 cursor:pointer;box-shadow:0 0 10px #39ff1420;
}
button:active{transform:scale(.98);box-shadow:0 0 20px var(--g)}
.result {
 padding:12px;background:#020603;border-left:2px solid var(--g);
 color:#b9ffae;font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere;
 min-height:35px;margin-top:8px;
}

.result-card{
 margin:10px 0;padding:12px;border:1px solid var(--line);
 border-radius:8px;background:linear-gradient(140deg,#0b180d,#030704);
 overflow-wrap:anywhere;
}
.report-heading{color:var(--g);font-weight:bold;margin-bottom:12px}
.report-section{color:var(--y);margin:17px 0 8px;font-size:12px}
.report-meta{color:var(--muted);font-size:11px;margin:5px 0;overflow-wrap:anywhere}
.result-source{color:var(--g);font-size:10px}
.result-title{color:#e1ffe0;font-size:13px;margin:8px 0}
.result-description{color:#b9ffae;font-size:12px;line-height:1.5}
.source-status{padding:9px;margin:6px 0;border:1px solid var(--line);border-radius:6px}
.source-ok{color:var(--g)}
.source-error{color:#ff7777;font-size:11px;overflow-wrap:anywhere}
.result-link{display:inline-block;margin-top:10px;color:var(--y);font-weight:bold}

a{color:var(--y)}
footer{text-align:center;padding:25px;color:#50734b;font-size:10px}
.toggle{display:flex;align-items:center;gap:9px;font-size:11px;color:var(--muted)}
.toggle input{width:auto}
#remoteOperator{display:block;width:100%;height:680px;border:1px solid var(--g);border-radius:8px;background:#050805}
@media(max-width:600px){#remoteOperator{height:620px}}
@media(min-width:650px){.grid{grid-template-columns:repeat(4,1fr)}}
</style>
</head>
<body>
<header>
 <span class="brand">DANTEZ CYBER CORE</span>
 <span class="status">● СИСТЕМА АКТИВНА</span>
 <div class="sub">ЦЕНТР КИБЕРУПРАВЛЕНИЯ // NEON OVERDRIVE v0.6</div>
</header>
<main>
 <div class="core">
  <div class="orb"></div>
  <h1>НЕЙРОННОЕ ЯДРО</h1>
  <div class="small">СИСТЕМА ГОТОВА К РАБОТЕ</div>
 </div>

 <div class="grid">
  <div class="card" onclick="go('osint')"><div class="icon">⌕</div><b>РАЗВЕДКА OSINT</b><p>Поиск открытых публикаций и публичных профилей</p></div>
  <div class="card" onclick="go('phone')"><div class="icon">▣</div><b>АНАЛИЗ НОМЕРОВ</b><p>Формат, код страны и нумерация</p></div>
  <div class="card" onclick="go('location')"><div class="icon">◎</div><b>ГЕОЛОКАЦИЯ</b><p>Передача местоположения с разрешения владельца</p></div>
  <div class="card" onclick="go('remote')"><div class="icon">▤</div><b>УДАЛЁННАЯ ПОДДЕРЖКА</b><p>Приглашения и подтверждённые сессии</p></div>
  <div class="card" onclick="go('network')"><div class="icon">⌘</div><b>СЕТЕВАЯ АНАЛИТИКА</b><p>DNS и проверка сетевых параметров</p></div>
  <div class="card" onclick="go('monitor')"><div class="icon">◉</div><b>МОНИТОРИНГ</b><p>Информация о собственном устройстве</p></div>
  <div class="card" onclick="go('threat')"><div class="icon">⬡</div><b>АНАЛИЗ УГРОЗ</b><p>Проверка подозрительных доменов</p></div>
  <div class="card" onclick="go('reports')"><div class="icon">▧</div><b>ОТЧЁТЫ</b><p>Журнал выполненных проверок</p></div>
 </div>

 <section class="panel" id="osint">
  <h2>01 // DANTEZ INTELLIGENCE ENGINE</h2>
  <input id="fullname" placeholder="Введите тему или имя для поиска публичных новостей">
  <button onclick="searchName()">СОБРАТЬ ЕДИНЫЙ ОТЧЁТ</button>
  <div class="result" id="osintout">Ожидание поискового запроса...</div>
 </section>

 <section class="panel" id="phone">
  <h2>02 // АНАЛИЗ ТЕЛЕФОННОГО НОМЕРА</h2>
  <input id="phoneval" placeholder="+380XXXXXXXXX">
  <button onclick="phoneCheck()">ПРОВЕРИТЬ ФОРМАТ</button>
  <div class="result" id="phoneout"></div>
 </section>

 <section class="panel" id="location">
  <h2>03 // ЗАПРОС ПЕРЕДАЧИ ГЕОЛОКАЦИИ</h2>
  <p class="small">Владелец устройства самостоятельно открывает приглашение и отдельно разрешает браузеру передать координаты.</p>
  <input id="invtitle" placeholder="Заголовок приглашения">
  <textarea id="invtext" placeholder="Текст, который увидит получатель">Предлагаю передать местоположение для этой сессии. Передача произойдёт только после твоего отдельного согласия.</textarea>
  <input id="invbutton" placeholder="Название кнопки" value="Разрешить передачу">
  <button onclick="createInvite('location')">СОЗДАТЬ ПРИГЛАШЕНИЕ</button>
  <div class="result" id="inviteout">Приглашения пока нет.</div>
 </section>

 <section class="panel" id="remote">
  <h2>04 // УДАЛЁННАЯ ТЕХНИЧЕСКАЯ ПОДДЕРЖКА</h2>
  <p class="small">Создаёт приглашение на поддержку. Просмотр экрана и управление потребуют отдельного приложения-компаньона и системного подтверждения Android. Одна ссылка не предоставляет доступ к устройству.</p>
  <input id="remotetitle" placeholder="Заголовок приглашения">
  <textarea id="remotetext" placeholder="Условия подключения">Ты приглашён в защищённую сессию технической поддержки. Перед подключением ознакомься с разрешениями.</textarea>
  <input id="remotebutton" placeholder="Название кнопки" value="Подтвердить подключение">
  <button onclick="createInvite('remote')">СОЗДАТЬ ССЫЛКУ ПОДДЕРЖКИ</button>
  <div class="result" id="remoteout"></div>
 </section>

 <section class="panel" id="remoteViewer" style="display:none">
  <h2>05 // LIVE SCREEN VIEW</h2>
  <p class="small" id="remoteViewerStatus">Ожидание отдельного согласия на демонстрацию экрана…</p>
  <iframe id="remoteOperator" title="Операторская панель" allow="autoplay; encrypted-media" referrerpolicy="same-origin"></iframe>
 </section>

 <section class="panel" id="network">
  <h2>05 // DNS-АНАЛИЗ</h2>
  <input id="domain" placeholder="example.com">
  <button onclick="dnsCheck()">ПРОВЕРИТЬ DNS</button>
  <div class="result" id="dnsout"></div>
 </section>

 <section class="panel" id="monitor">
  <h2>06 // МОНИТОРИНГ УСТРОЙСТВА</h2>
  <button onclick="systemCheck()">СОБРАТЬ ДАННЫЕ</button>
  <div class="result" id="sysout"></div>
 </section>

 <section class="panel" id="threat">
  <h2>07 // ПРОВЕРКА ПОДОЗРИТЕЛЬНОГО ДОМЕНА</h2>
  <input id="threatdomain" placeholder="Домен для проверки">
  <button onclick="threatCheck()">ПРОВЕРИТЬ ЧЕРЕЗ ОТКРЫТЫЕ СЕРВИСЫ</button>
  <div class="result" id="threatout"></div>
 </section>

 <section class="panel" id="reports">
  <h2>08 // ЖУРНАЛ СОБЫТИЙ</h2>
  <div class="result" id="log">Система запущена. Ожидание операций...</div>
 </section>

 <section class="panel">
  <h2>НАСТРОЙКИ ЭФФЕКТОВ</h2>
  <label class="toggle"><input type="checkbox" id="sound" checked> Звуки нажатий</label>
  <label class="toggle"><input type="checkbox" id="motion" checked> Анимации и свечение</label>
 </section>
</main>
<footer>DANTEZ CYBER CORE // NEON OVERDRIVE // ЛОКАЛЬНАЯ ПАНЕЛЬ</footer>
<script>
const $=id=>document.getElementById(id);
function log(s){
 $('log').textContent=new Date().toLocaleTimeString()+' — '+s+'\\n'+$('log').textContent;
 fetch('/api/event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({'событие':s})}).catch(()=>{});
}
async function loadEvents(){
 try{
  let r=await fetch('/api/events');
  let events=await r.json();
  $('log').textContent=events.map(e=>e['время']+' — '+e['событие']).join('\\n') || 'Журнал пока пуст.';
 }catch(e){$('log').textContent='Не удалось загрузить журнал.'}
}
loadEvents();
function beep(){
 if(!$('sound').checked)return;
 try{
  const c=new(window.AudioContext||window.webkitAudioContext)();
  const o=c.createOscillator(),g=c.createGain();
  o.connect(g);g.connect(c.destination);o.frequency.value=720;
  g.gain.setValueAtTime(.035,c.currentTime);
  g.gain.exponentialRampToValueAtTime(.001,c.currentTime+.07);
  o.start();o.stop(c.currentTime+.07);
 }catch(e){}
}
document.addEventListener('click',e=>{if(e.target.closest('button,.card'))beep()});
$('motion').onchange=()=>document.body.style.setProperty('--g',$('motion').checked?'#39ff14':'#83b879');
function go(id){$(id).scrollIntoView({behavior:'smooth'});log('Открыт модуль '+id)}
async function searchName(){
 let q=$('fullname').value.trim();
 if(!q)return;

 const out=$('osintout');
 out.textContent='DANTEZ: поиск публичных публикаций...';
 log('Запущен поиск публичных публикаций');

 try{
  let r=await fetch('/api/analyze',{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({query:"фио: "+q})
  });

  let d=await r.json();
  if(!r.ok)throw new Error(d.error||'Ошибка поиска');

  out.replaceChildren();

  function addText(parent,tag,value,className){
   const el=document.createElement(tag);
   if(className)el.className=className;
   el.textContent=value==null?'':String(value);
   parent.appendChild(el);
   return el;
  }

  addText(out,'div','DANTEZ CYBER CORE // INTELLIGENCE REPORT','report-heading');
  addText(out,'div','ЗАПРОС: '+d.запрос,'report-meta');
  addText(out,'div','ВРЕМЯ: '+d['время анализа'],'report-meta');
  addText(out,'div','ВСЕГО ПУБЛИКАЦИЙ: '+d.количество,'report-meta');

  addText(out,'h3','СТАТУСЫ ИСТОЧНИКОВ','report-section');

  const statuses=d['статусы источников']||{};
  Object.entries(statuses).forEach(([name,status])=>{
   const card=addText(out,'div','', 'source-status');
   const ok=status.статус==='ok';
   addText(card,'b',name+' — '+(ok?'ДОСТУПЕН':'ОШИБКА'),
           ok?'source-ok':'source-error');
   addText(card,'div','Результатов: '+(status.результатов||0),'report-meta');
   if(status.ошибка){
    addText(card,'div','Ошибка: '+status.ошибка,'source-error');
   }
  });

  if(d['ошибки источников']&&d['ошибки источников'].length){
   addText(out,'h3','ПРЕДУПРЕЖДЕНИЯ','report-section');
   d['ошибки источников'].forEach(error=>{
    addText(out,'div',error,'source-error');
   });
  }

  addText(out,'h3','НАЙДЕННЫЕ ПУБЛИКАЦИИ','report-section');

  if(!d.публикации||!d.публикации.length){
   addText(out,'div','Публикации не найдены. Проверь запрос или попробуй другую формулировку.');
  }else{
   d.публикации.forEach((a,i)=>{
    const card=addText(out,'article','', 'result-card');

    addText(card,'div',String(i+1).padStart(2,'0')+' // '+(a.источник||'Источник не указан'),'result-source');
    addText(card,'h3',a.заголовок||'Без заголовка','result-title');

    if(a.описание){
     addText(card,'p',a.описание,'result-description');
    }

    addText(card,'div','Дата: '+(a.дата||'Не указана'),'report-meta');
    addText(card,'div','Язык: '+(a.язык||'Не указан'),'report-meta');
    addText(card,'div','Страна источника: '+(a['страна источника']||'Не указана'),'report-meta');

    try{
     const parsed=new URL(a.ссылка);
     if(parsed.protocol==='https:'){
      const link=document.createElement('a');
      link.href=parsed.href;
      link.target='_blank';
      link.rel='noopener noreferrer';
      link.textContent='ОТКРЫТЬ ИСТОЧНИК ↗';
      link.className='result-link';
      card.appendChild(link);
     }else{
      addText(card,'div','Ссылка: '+a.ссылка,'report-meta');
     }
    }catch(e){
     addText(card,'div','Ссылка недоступна','report-meta');
    }
   });
  }

  addText(out,'h3','ПРИМЕЧАНИЕ','report-section');
  addText(out,'div',d.примечание||'','report-meta');
  log('Поиск публичных публикаций завершён');
 }catch(e){
  out.textContent='ОШИБКА: '+e.message;
  log('Ошибка поиска публикаций: '+e.message);
 }
}
async function phoneCheck(){
 let v=$('phoneval').value.trim();
 let digits=v.replace(/\D/g,'');
 let valid=/^\+?[0-9 ()-]{7,22}$/.test(v);
 $('phoneout').textContent='Введено: '+v+'\\nЦифр: '+digits.length+'\\nФормат: '+(valid?'похож на телефонный номер':'не распознан')+'\\nЭто не устанавливает владельца или местоположение номера.';
 log('Проверен формат телефонного номера');
}
async function createInvite(kind){
 let title=$(kind==='location'?'invtitle':'remotetitle').value;
 let message=$(kind==='location'?'invtext':'remotetext').value;
 let button=$(kind==='location'?'invbutton':'remotebutton').value;
 let r=await fetch('/api/invite',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,title,message,button})});
 let d=await r.json();
 let el=$(kind==='location'?'inviteout':'remoteout');
 el.textContent='Ссылка: '+d.url+'\\nТокен: '+d.token;
 if(kind==='remote'){
   let status=document.createElement('p');
   let info=document.createElement('small');
   status.textContent='Статус: Ожидает подтверждения';
   info.textContent='Ожидание согласия пользователя…';
   el.appendChild(status);
   el.appendChild(info);
   let attempts=0, opened=false;
   async function checkStatus(){
     attempts++;
     try{
       let q=await fetch('/api/remote-status/'+d.token,{credentials:'same-origin'});
       if(!q.ok) throw new Error('HTTP '+q.status);
       let v=await q.json();
       status.textContent='Статус: '+(v.status||'Неизвестно');
       info.textContent='Проверено: '+new Date().toLocaleTimeString();
       if(v.screen_consent && !opened){
         opened=true;
         const panel=$('remoteViewer');
         const frame=$('remoteOperator');
         panel.style.display='block';
         $('remoteViewerStatus').textContent='Согласие получено. Оператор подключается; запуск трансляции на устройстве пользователя всё ещё требует его действия и разрешения Android.';
         frame.src='/operator?session='+encodeURIComponent(d.token);
         panel.scrollIntoView({behavior:'smooth',block:'start'});
         return;
       }
       if(v.status==='Истекло') return;
     }catch(e){
       info.textContent='Ошибка связи: '+e.message+'. Повторная проверка…';
     }
     if(attempts<720) setTimeout(checkStatus,2000);
     else info.textContent+=' Проверка остановлена по тайм-ауту.';
   }
   checkStatus();
 }
 log('Создано приглашение '+kind);
}
async function dnsCheck(){
 let d=$('domain').value.trim();if(!d)return;
 let r=await fetch('/api/dns?domain='+encodeURIComponent(d));let x=await r.json();
 $('dnsout').textContent=JSON.stringify(x,null,2);log('DNS-проверка '+d);
}
async function systemCheck(){
 let r=await fetch('/api/status');let x=await r.json();
 $('sysout').textContent=JSON.stringify(x,null,2);log('Получены сведения о системе');
}
function threatCheck(){
 let d=$('threatdomain').value.trim();if(!d)return;
 let e=encodeURIComponent(d);
 $('threatout').innerHTML='<a target="_blank" rel="noopener" href="https://www.virustotal.com/gui/domain/'+e+'">Проверить в VirusTotal</a><br><a target="_blank" rel="noopener" href="https://urlscan.io/search/#domain:'+e+'">Посмотреть в URLScan</a>';
 log('Подготовлены внешние проверки домена '+d);
}
</script>
</body></html>
"""

def page_invite(token):
    item = get_invitation(token)
    if not item:
        return "<h2>Приглашение не найдено или истекло</h2>"

    safe = lambda s: (str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace('"',"&quot;"))
    token_js = json.dumps(token)

    if item["kind"] == "location":
        extra = ""
        action = """
if(!navigator.geolocation){out.textContent='Геолокация не поддерживается';return}
navigator.geolocation.getCurrentPosition(async p=>{
 let r=await fetch('/api/location/'+TOKEN,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lat:p.coords.latitude,lon:p.coords.longitude,accuracy:p.coords.accuracy})});
 out.textContent=r.ok?'Местоположение передано.':'Не удалось передать местоположение';
},e=>out.textContent='Передача не разрешена: '+e.message);
""".replace("TOKEN", token_js)
    else:
        action = """
let r=await fetch('/api/remote-consent/'+TOKEN,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({consent:true})});
let d=await r.json();
if(!r.ok){out.textContent=d.error||'Ошибка';return}
out.textContent='Общее согласие зарегистрировано. Для экрана требуется отдельное согласие.';
""".replace("TOKEN", token_js)

        extra = """
<label><input type="checkbox" id="screenAgree"> Я отдельно разрешаю видимую трансляцию экрана и понимаю, что Android запросит системное подтверждение.</label><br><br>
<button id="screenGo" style="padding:14px;background:#163b12;color:#d7ff00;border:1px solid #39ff14;width:100%">Подтвердить согласие на экран</button>
"""

    html = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Приглашение DANTEZ</title>
<body style="background:#030604;color:#dfffdf;font:16px monospace;padding:25px">
<h2 style="color:#39ff14">"""+safe(item["title"])+"""</h2>
<p>"""+safe(item["message"])+"""</p>
<p>Тип запроса: """+safe(item["kind"])+"""</p>
<p>Продолжение возможно только после явного согласия. Трансляция экрана должна быть видимой и запускаться самим пользователем через системное разрешение Android.</p>
<label><input type="checkbox" id="agree"> Я прочитал(а) условия и согласен(на) продолжить.</label><br><br>
<button id="go" style="padding:14px;background:#163b12;color:#d7ff00;border:1px solid #39ff14;width:100%">"""+safe(item["button"])+"""</button><br><br>
"""+extra+"""
<pre id="out"></pre>
<script>
const out=document.getElementById('out');
document.getElementById('go').onclick=async()=>{
 if(!document.getElementById('agree').checked){alert('Сначала отметьте согласие.');return}
 try{"""+action+"""}
 catch(e){out.textContent='Ошибка связи: '+e.message}
};
"""
    if item["kind"] == "remote":
        html += """
document.getElementById('screenGo').onclick=async()=>{
 if(!document.getElementById('screenAgree').checked){alert('Сначала отдельно отметьте согласие на экран.');return}
 try{
  let r=await fetch('/api/screen-consent/'+"""+token_js+""",{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({consent:true})});
  let d=await r.json();
  out.innerHTML=r.ok?'Отдельное согласие зарегистрировано. <a href="/share/'+"""+token_js+"""+'">Открыть страницу демонстрации</a>. Запуск произойдёт только после вашего нажатия и системного разрешения Android.':(d.error||'Ошибка');
 }catch(e){out.textContent='Ошибка связи: '+e.message}
};
"""
    return html+"</script></body></html>"


class Handler(BaseHTTPRequestHandler):
    def send(self, data, typ="text/html; charset=utf-8", status=200):
        raw=data.encode() if isinstance(data,str) else data
        self.send_response(status)
        self.send_header("Content-Type",typ)
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        n=int(self.headers.get("Content-Length",0))
        return json.loads(self.rfile.read(n) or b"{}")

    def require_admin(self):
        password = os.environ.get("DANTEZ_ADMIN_PASSWORD", "")
        if not password:
            try:
                with open(os.path.expanduser("~/.dantez_admin_password"), encoding="utf-8") as f:
                    password = f.read().strip()
            except OSError:
                password = ""
        if not password:
            self.send("Пароль администратора не настроен.", status=503)
            return False
        try:
            scheme, encoded = self.headers.get("Authorization", "").split(" ", 1)
            if scheme.lower() != "basic":
                raise ValueError("auth")
            decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
            username, supplied = decoded.split(":", 1)
            valid = (hmac.compare_digest(username, "admin") and
                     hmac.compare_digest(supplied, password))
        except Exception:
            valid = False
        if not valid:
            self.send_response(401)
            self.send_header("WWW-Authenticate",
                             'Basic realm="DANTEZ CYBER CORE", charset="UTF-8"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        return True

    def do_GET(self):
        p=urlparse(self.path)
        if not (p.path.startswith("/invite/") or p.path.startswith("/share/")) and not self.require_admin():
            return
        if p.path=="/operator":
            try:
                with open(os.path.expanduser(
                    "~/dantez_data/webrtc/operator.html"
                ), encoding="utf-8") as f:
                    page = f.read().replace(
                        "__SIGNAL_URL__",
                        json.dumps(os.environ.get("DANTEZ_SIGNAL_URL", ""))
                    )
                    auto_connect = """
<script>
window.addEventListener('load', () => {
  const token = new URLSearchParams(location.search).get('session') || '';
  if (!/^[a-f0-9]{32}$/i.test(token)) return;
  const field = document.getElementById('session');
  const button = document.getElementById('connect');
  if (field && button) {
    field.value = token;
    button.click();
  }
});
</script>
"""
                    page = page.replace("</body>", auto_connect + "</body>")
                    return self.send(page)
            except OSError:
                return self.send(
                    "Страница оператора не найдена.",
                    status=404
                )

        if p.path=="/":
            return self.send(HTML)
        if p.path.startswith("/share/"):
            token = p.path.split("/")[-1]
            item = get_invitation(token)
            if not item or item.get("kind") != "remote" or not item.get("screen_consent_at"):
                return self.send("Демонстрация недоступна: требуется действующее приглашение и отдельное согласие.", status=403)
            try:
                with open(os.path.expanduser("~/dantez_data/webrtc/guest.html"), encoding="utf-8") as f:
                    page = f.read().replace("__SIGNAL_URL__", json.dumps(os.environ.get("DANTEZ_SIGNAL_URL", "")))
                return self.send(page)
            except OSError:
                return self.send("Страница демонстрации не найдена.", status=404)
        if p.path.startswith("/invite/"):
            return self.send(page_invite(p.path.split("/")[-1]))
        if p.path.startswith("/api/remote-status/"):
            token=p.path.rsplit("/",1)[-1]
            item=get_invitation(token)
            if not item or item.get("kind")!="remote":
                return self.send('{"error":"Приглашение не найдено"}',"application/json",404)
            return self.send(json.dumps({"status":item.get("status","Ожидает подтверждения"),"screen_consent":bool(item.get("screen_consent_at"))},ensure_ascii=False),"application/json")
        if p.path=="/api/status":
            import shutil
            data={"платформа":platform.platform(),"Python":platform.python_version(),
                  "свободное место":shutil.disk_usage(os.path.expanduser("~")).free,
                  "сервер":"работает","время":datetime.now().isoformat(timespec="seconds")}
            return self.send(json.dumps(data,ensure_ascii=False),"application/json")
        if p.path=="/api/events":
            return self.send(json.dumps(load_events(), ensure_ascii=False),
                             "application/json")
        if p.path=="/api/dns":
            d=unquote(p.query.split("domain=",1)[-1]).split("&")[0]
            try: result={"домен":d,"IP":socket.gethostbyname(d)}
            except Exception as e: result={"ошибка":str(e)}
            return self.send(json.dumps(result,ensure_ascii=False),"application/json")
        self.send("Не найдено",status=404)

    def do_POST(self):
        p=urlparse(self.path)
        public_consent = (
            p.path.startswith("/api/remote-consent/") or
            p.path.startswith("/api/screen-consent/") or
            p.path.startswith("/api/location/")
        )
        if not public_consent and not self.require_admin():
            return
        if p.path == "/api/operator-session":
            token = secrets.token_urlsafe(32)
            session_file = os.path.expanduser(
                "~/dantez_data/webrtc/operator_sessions.json"
            )
            now = datetime.now()
            stored = {}

            try:
                with open(session_file, encoding="utf-8") as f:
                    old_sessions = json.load(f)
                if isinstance(old_sessions, dict):
                    for key, expiry in old_sessions.items():
                        try:
                            if datetime.fromisoformat(expiry) > now:
                                stored[key] = expiry
                        except (TypeError, ValueError):
                            pass
            except (OSError, ValueError):
                pass

            digest = hashlib.sha256(token.encode()).hexdigest()
            stored[digest] = (
                now + timedelta(minutes=10)
            ).isoformat(timespec="seconds")

            tmp = session_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(stored, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, session_file)

            return self.send(
                json.dumps({
                    "token": token,
                    "expires_in": 600
                }),
                "application/json"
            )

        if p.path=="/api/analyze":
            try:
                x=self.body()
                data=analyze_public_news(str(x.get("query", "")))
                save_event("Поиск публичных публикаций: "+data["запрос"])
                return self.send(json.dumps(data,ensure_ascii=False),
                                 "application/json")
            except ValueError as e:
                return self.send(json.dumps({"error":str(e)},ensure_ascii=False),
                                 "application/json",400)
            except Exception as e:
                print("ANALYZE ERROR:", type(e).__name__, str(e)[:500], flush=True)
                return self.send(
                    json.dumps({"error":"Не удалось выполнить анализ."}, ensure_ascii=False),
                    "application/json",500
                )
        if p.path=="/api/event":
            x=self.body()
            message=x.get("событие", "")
            if not isinstance(message, str) or not message.strip():
                return self.send('{"error":"Пустое событие"}',
                                 "application/json", 400)
            save_event(message)
            return self.send('{"ok":true}', "application/json")
        if p.path=="/api/invite":
            x=self.body()
            token=uuid.uuid4().hex
            kind=x.get("kind","location")
            if kind not in ("location","remote"):
                return self.send('{"error":"Недопустимый тип приглашения"}',"application/json",400)
            INVITATIONS[token]={"kind":kind,
                "title":x.get("title") or "Приглашение DANTEZ",
                "message":x.get("message",""),
                "button":x.get("button") or "Подтвердить",
                "created":datetime.now().isoformat(timespec="seconds"),
                "expires_at":(datetime.now()+timedelta(hours=24)).isoformat(timespec="seconds"),
                "status":"Ожидает подтверждения" if kind=="remote" else "Создано"}
            save_invitations()
            save_event("Создано приглашение: "+kind)
            host=self.headers.get("Host","127.0.0.1:8765")
            return self.send(json.dumps({"token":token,"url":(os.environ.get("DANTEZ_PUBLIC_URL","").rstrip("/") or ("http://"+host))+"/invite/"+token},ensure_ascii=False),"application/json")
        if p.path.startswith("/api/remote-consent/"):
            token=p.path.rsplit("/",1)[-1]
            item=get_invitation(token)
            if not item or item.get("kind")!="remote":
                return self.send('{"error":"Приглашение не найдено"}',"application/json",404)
            if item.get("status")!="Ожидает подтверждения":
                return self.send('{"error":"Приглашение уже обработано"}',"application/json",409)
            x=self.body()
            if x.get("consent") is not True:
                return self.send('{"error":"Требуется явное согласие"}',"application/json",400)
            item["status"]="Согласие получено"
            item["accepted_at"]=datetime.now().isoformat(timespec="seconds")
            item["used_at"]=item["accepted_at"]
            save_invitations()
            save_event("Получено согласие на техническую поддержку")
            print("Получено согласие на техническую поддержку:",token,flush=True)
            return self.send('{"ok":true}',"application/json")
        if p.path.startswith("/api/screen-consent/"):
            token=p.path.rsplit("/",1)[-1]
            item=get_invitation(token)
            if not item or item.get("kind")!="remote":
                return self.send('{"error":"Приглашение не найдено"}',"application/json",404)
            if item.get("status")!="Согласие получено":
                return self.send('{"error":"Сначала требуется общее согласие"}',"application/json",409)
            x=self.body()
            if x.get("consent") is not True:
                return self.send('{"error":"Требуется отдельное согласие на экран"}',"application/json",400)
            item["screen_consent_at"]=datetime.now().isoformat(timespec="seconds")
            save_invitations()
            save_event("Получено отдельное согласие на трансляцию экрана")
            return self.send('{"ok":true}',"application/json")
        if p.path.startswith("/api/location/"):
            token=p.path.split("/")[-1]
            item=get_invitation(token)
            if not item or item.get("kind")!="location":
                return self.send('{"error":"Приглашение не найдено или истекло"}', "application/json",404)
            if item.get("status")!="Создано":
                return self.send('{"error":"Приглашение уже использовано"}', "application/json",409)
            x=self.body()
            item["location"]={"lat":x.get("lat"),"lon":x.get("lon"),"accuracy":x.get("accuracy")}
            item["status"]="Местоположение получено"
            item["used_at"]=datetime.now().isoformat(timespec="seconds")
            save_invitations()
            save_event("Получена геолокация по явному согласию")
            print("Передана геолокация по согласию:",item["location"])
            return self.send('{"ok":true}',"application/json")
        self.send("{}", "application/json",404)

    def log_message(self, fmt, *args):
        print(datetime.now().strftime("%H:%M:%S"), "-", fmt%args)

print("DANTEZ CYBER CORE v0.6 запущен: http://127.0.0.1:8765")
print("Остановка: Ctrl+C")
HTTPServer((HOST,PORT),Handler).serve_forever()
