from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
import threading, json, shutil, tempfile, re, math
from playwright.sync_api import sync_playwright

BASE=Path('trofoprosal').resolve()
KEY='trofoprosal.readingPosition'
LEGACY='trofoprosal.readingPage'
source=(BASE/'index.html').read_text()
original=Path('original.html').read_text()
assert re.sub(r' data-block-id="[^"]+"','',source.split('<article data-part="1"')[1].split('</article>')[0]) == original.split('<article data-part="1"')[1].split('</article>')[0]
assert source.split('<style>')[0]==original.split('<style>')[0]
assert source.count('id="page-2"')==1
print('PASS narrative, metadata, legacy anchor byte preservation')
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)
 shutil.copytree(BASE,root/'site')
 site=root/'site'
 # Future-part fixture is local ONLY.
 second='\n<article data-part="2" aria-label="Part 2" hidden>\n'+''.join(f'<p data-block-id="p2-b{i:02}">Fixture paragraph {i} ' + 'example text '*15 + '</p>\n' for i in range(1,9))+'</article>\n'
 (site/'fixture.html').write_text(source.replace('</article>\n</main>','</article>'+second+'</main>'))
 # Simulate a future edited release, deleting a legacy paragraph and moving another.
 moved=re.search(r'<p data-block-id="p1-b12"[^>]*>.*?</p>',source,re.S).group()
 movedsource=source.replace(moved,'').replace('<p data-block-id="p1-b05">',moved+'\n<p data-block-id="p1-b05">')
 (site/'moved.html').write_text(movedsource)
 (site/'deleted.html').write_text(re.sub(r'<p data-block-id="p1-b12"[^>]*>.*?</p>','',source,flags=re.S))
 class Quiet(SimpleHTTPRequestHandler):
  def log_message(self,*args): pass
 server=ThreadingHTTPServer(('127.0.0.1',0),partial(Quiet,directory=temp))
 threading.Thread(target=server.serve_forever,daemon=True).start()
 url=f'http://127.0.0.1:{server.server_port}/site/'
 with sync_playwright() as pw:
  b=pw.chromium.launch(executable_path=shutil.which('google-chrome') or shutil.which('google-chrome-stable') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
  print('Chromium',b.version)
  errors=[]
  def page(context,route='',width=360,height=640):
   p=context.new_page()
   p.set_viewport_size({'width':width,'height':height})
   p.on('pageerror',lambda err:errors.append(str(err)))
   p.goto(url+route)
   p.wait_for_load_state('load')
   return p
  def read(p): return p.evaluate("(key)=>JSON.parse(localStorage.getItem(key)||'null')",KEY)
  def scroll(p,y): p.evaluate('(y)=>scrollTo(0,y)',y)
  def at(p,id,fraction=0):
   return p.evaluate("""([id,f])=>{let e=document.querySelector('[data-block-id="'+id+'"]');let top=e.getBoundingClientRect().top+scrollY;let next=e.nextElementSibling;let end=next?next.getBoundingClientRect().top+scrollY:document.scrollingElement.scrollHeight;return Math.min(document.scrollingElement.scrollHeight-document.scrollingElement.clientHeight,top+f*(end-top))}""",[id,fraction])
  def near(p,y,tol=12):
   got=p.evaluate('scrollY')
   assert abs(got-y)<=tol,(got,y)
  def labels(p): return p.locator('#save').inner_text()
  def assert_layout(p,w,h):
   p.wait_for_function('document.querySelector("main").style.getPropertyValue("--nav-height") !== ""')
   geo=p.evaluate("""()=>({w:document.documentElement.clientWidth,sw:document.scrollingElement.scrollWidth,nav:document.querySelector('nav').getBoundingClientRect().toJSON(),buttons:[...document.querySelectorAll('nav button')].map(e=>e.getBoundingClientRect().toJSON()),size:parseFloat(getComputedStyle(document.querySelector('main')).fontSize),arrow:document.querySelector('.arrow').getBoundingClientRect().toJSON()})""")
   assert geo['sw'] <= geo['w']+1,geo
   assert len(geo['buttons'])==3
   assert all(x['width']>=43.9 and x['height']>=43.9 and x['left']>=-1 and x['right']<=w+1 for x in geo['buttons']),geo
   assert geo['nav']['bottom']<=h+1 and geo['arrow']['width']>8 and geo['arrow']['height']>8,geo
   scroll(p,10**7)
   p.wait_for_function("""()=>document.querySelector('.end').getBoundingClientRect().bottom <= document.querySelector('nav').getBoundingClientRect().top+1""")
   return geo['size']
  sizes=[]
  for w,h in [(320,568),(360,640),(768,1024),(1440,900),(2560,1440),(844,320),(160,284)]:
   ctx=b.new_context(viewport={'width':w,'height':h},has_touch=w<=360)
   p=page(ctx,width=w,height=h)
   sz=assert_layout(p,w,h)
   sizes.append((w,h,sz))
   if w==360:
    p.locator('#save').tap();assert labels(p)=='Saved'
   if w in [360,1440]: p.screenshot(path=f'/tmp/trofoprosal-{w}.png')
   ctx.close()
  print('PASS seven viewport sizes, 44px controls and final paragraph clearance:',sizes)
  ctx=b.new_context(viewport={'width':640,'height':900})
  p=page(ctx,width=640,height=900)
  p.evaluate("document.documentElement.style.fontSize='200%'")
  assert_layout(p,640,900)
  print('PASS 200% root font size reflow')
  p.evaluate("document.documentElement.style.fontSize=''")
  p.set_viewport_size({'width':360,'height':640})
  # Save and reload at same viewport, then reflow.
  pos=at(p,'p1-b10',.35);scroll(p,pos)
  p.locator('#save').click()
  p.wait_for_function("document.querySelector('#save').textContent==='Saved'")
  assert read(p)['version']==2 and read(p)['blockId']=='p1-b10', read(p)
  mark=read(p)
  p.reload(); near(p,at(p,mark['blockId'],mark['fraction']))
  assert labels(p)=='Saved'
  p.set_viewport_size({'width':768,'height':950});p.reload()
  near(p,at(p,mark['blockId'],mark['fraction']))
  print('PASS v2 save/reload and viewport changes')
  # Bottom restore, saved state, and no auto-write.
  scroll(p,10**7);p.locator('#save').click();mark=read(p)
  p.reload();near(p,at(p,mark['blockId'],mark['fraction']))
  assert labels(p)=='Saved'
  scroll(p,0);p.wait_for_function("document.querySelector('#save').textContent==='Save'")
  assert read(p)==mark
  print('PASS bottom save/restore, explicit-only persistence')
  # Legacy index, moved paragraph, no write on migration.
  old={'part':1,'block':12,'fraction':.11}
  p.evaluate("([k,m])=>localStorage.setItem(k,JSON.stringify(m))",[KEY,old])
  p.goto(url+'moved.html#part-1'); near(p,at(p,'p1-b12',.11))
  assert read(p)==old
  p.locator('#save').click();assert read(p)['blockId']=='p1-b12'
  p.evaluate("([k,m])=>localStorage.setItem(k,JSON.stringify(m))",[KEY,old])
  p.goto(url+'deleted.html#part-1');near(p,at(p,'p1-b11',0))
  assert labels(p)=='Save'
  print('PASS stable legacy movement and deletion fallback')
  # Corrupt new JSON + valid legacy, direct old hash must override saved mark.
  p.evaluate("([k,l])=>{localStorage.setItem(k,'{broken');localStorage.setItem(l,'2')}",[KEY,LEGACY])
  p.goto(url+'#part-1'); anchor=p.locator('#page-2').bounding_box()
  assert p.evaluate('scrollY')>0 and anchor['y']>=-1 and anchor['y']<950,anchor
  p.evaluate("([k,l])=>{localStorage.setItem(k,JSON.stringify({part:1,block:1e100,fraction:0}));localStorage.removeItem(l)}",[KEY,LEGACY])
  p.reload();near(p,0)
  for invalid in [{'part':1,'block':24,'fraction':0},{'part':1,'block':1,'fraction':2},{'part':9,'block':1,'fraction':0},{'version':2,'part':1,'blockId':'unknown','fraction':0}]:
   p.evaluate("([k,m])=>localStorage.setItem(k,JSON.stringify(m))",[KEY,invalid]);p.reload();near(p,0)
   assert labels(p)=='Save'
  p.evaluate("([k,m])=>localStorage.setItem(k,JSON.stringify(m))",[KEY,{'version':2,'part':1,'blockId':'start','fraction':0}])
  p.goto(url+'#page-2');assert p.evaluate('scrollY')>0
  p.goto(url+'#page-1');near(p,0)
  print('PASS malformed JSON, invalid fields, legacy key/hash precedence')
  # Two tabs update only persisted metadata.
  p.goto(url+'#part-1');scroll(p,0);p.locator('#save').click()
  p2=page(ctx,'#part-1',width=768,height=950)
  scroll(p2,at(p2,'p1-b10',.2));p2.locator('#save').click()
  p.wait_for_function("document.querySelector('#save').textContent==='Save'")
  near(p,0)
  assert read(p)['blockId']=='p1-b10',read(p)
  p2.evaluate('localStorage.clear()')
  p2.wait_for_timeout(50)
  p2.reload();near(p2,0);near(p,0)
  print('PASS cross-tab sync, clear, no scroll jump')
  # Keyboard and future part fixture.
  p.goto(url+'fixture.html#part-1');assert p.locator('#prev').is_disabled() and p.locator('#next').is_enabled()
  p.locator('#next').focus();p.keyboard.press('Enter')
  assert p.title()=='Trofoprosal - part 2' and p.locator('#next').is_disabled()
  assert p.evaluate('document.activeElement.id')=='heading'
  near(p,0)
  scroll(p,at(p,'p2-b03',.1));p.locator('#save').click();assert read(p)['part']==2
  p.reload();near(p,at(p,read(p)['blockId'],read(p)['fraction']))
  p.locator('#prev').click();assert p.title()=='Trofoprosal - part 1'
  assert p.evaluate('document.activeElement.id')=='heading'
  ctx.close()
  print('PASS synthetic part 2 navigation, focus and persisted bookmark')
  ctx=b.new_context(forced_colors='active')
  p=page(ctx)
  p.keyboard.press('Tab');assert p.evaluate('document.activeElement.id')=='save'
  p.keyboard.press('Space')
  assert labels(p)=='Saved'
  assert p.locator('.arrow').first.evaluate("e=>getComputedStyle(e).backgroundColor") != p.locator('#prev').evaluate("e=>getComputedStyle(e).backgroundColor")
  assert p.locator('#save').evaluate("e=>getComputedStyle(e).outlineStyle")=='solid'
  print('PASS native keyboard, forced-colors focus and arrow contrast styles')
  ctx.close()
  ctx=b.new_context(java_script_enabled=False)
  p=page(ctx)
  assert not p.locator('nav').is_visible() and p.locator('.end').is_visible()
  ctx.close()
  print('PASS no-JS readable prose, no dead controls')
  ctx=b.new_context()
  ctx.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw new DOMException('Denied','SecurityError')}})")
  p=page(ctx);p.locator('#save').click();assert labels(p)=='Unavailable'
  p.wait_for_function("document.querySelector('#save-status').textContent.includes('could not')")
  assert_layout(p,360,640)
  ctx.close()
  print('PASS denied storage, accessible failure and retry')
  assert not errors,errors
  print('PASS no browser JS errors')
  b.close()
 server.shutdown()
