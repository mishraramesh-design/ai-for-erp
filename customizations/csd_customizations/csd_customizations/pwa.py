"""Installable web app (PWA) for phones: manifest, icons and a small head script, served through the Python app.

No service worker and no offline cache on purpose: the PoC is online only (decision of 19 Dec 2026).
Installing needs HTTPS (the live site); over plain http a phone can still add a home-screen shortcut."""
import io
import json
import frappe

NAME = "CSD ERP"
BASE = "/api/method/csd_customizations.pwa."
COLOUR = "#1f3a5f"


@frappe.whitelist(allow_guest=True)
def manifest():
    data = {
        "name": "CSD ERP - Canteen Stores Department",
        "short_name": NAME,
        "description": "Canteen Stores Department ERP: depot, supplier, finance and board screens.",
        "start_url": "/app",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#ffffff",
        "theme_color": COLOUR,
        "icons": [
            {"src": BASE + "icon?size=192", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": BASE + "icon?size=512", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": BASE + "icon?size=512&maskable=1", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Supplier home", "url": "/supplier-home"},
            {"name": "URC home", "url": "/urc-home"},
        ],
    }
    frappe.local.response.filename = "manifest.webmanifest"
    frappe.local.response.filecontent = json.dumps(data).encode("utf-8")
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "inline"


@frappe.whitelist(allow_guest=True)
def icon(size=192, maskable=0):
    from PIL import Image, ImageDraw, ImageFont
    n = 512 if int(size or 0) >= 512 else 192
    img = Image.new("RGB", (n, n), COLOUR)
    d = ImageDraw.Draw(img)
    inset = int(n * (0.22 if int(maskable or 0) else 0.12))
    d.rounded_rectangle([inset, inset, n - inset, n - inset], radius=int(n * 0.12), outline="#ffffff", width=max(3, n // 40))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", int(n * 0.26))
    except Exception:
        font = ImageFont.load_default()
    d.text((n / 2, n / 2), "CSD", fill="#ffffff", font=font, anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    frappe.local.response.filename = "csd-icon-%d.png" % n
    frappe.local.response.filecontent = buf.getvalue()
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "inline"


@frappe.whitelist(allow_guest=True)
def head_js():
    js = (
        "(function(){var h=document.head;if(!h||document.querySelector('link[rel=manifest]'))return;"
        "function a(t,o){var e=document.createElement(t);for(var k in o)e.setAttribute(k,o[k]);h.appendChild(e);}"
        "a('link',{rel:'manifest',href:'" + BASE + "manifest'});"
        "a('meta',{name:'theme-color',content:'" + COLOUR + "'});"
        "a('meta',{name:'mobile-web-app-capable',content:'yes'});"
        "a('meta',{name:'apple-mobile-web-app-capable',content:'yes'});"
        "a('meta',{name:'apple-mobile-web-app-title',content:'" + NAME + "'});"
        "a('link',{rel:'apple-touch-icon',href:'" + BASE + "icon?size=192'});"
        "})();"
        # Role label in the desk top bar: the user's own (non-standard) roles, so each person sees which hat they wear.
        "(function(){var skip={'All':1,'Guest':1,'Desk User':1,'Employee':1,'Administrator':0,'Report Manager':1,"
        "'Dashboard Manager':1,'Workspace Manager':1,'Translator':1,'Newsletter Manager':1,'Blogger':1,'Website Manager':1,"
        "'Inbox User':1,'Prepared Report User':1,'Script Manager':1,'Customer':1,'Supplier':0};"
        "var tries=0;function put(){var b=window.frappe&&frappe.boot&&frappe.boot.user;var nav=document.querySelector('.navbar .navbar-nav, header.navbar .nav');"
        "if(!b||!b.roles){if(tries++<60)setTimeout(put,500);return;}if(!nav){if(tries++<60)setTimeout(put,500);return;}"
        "if(document.getElementById('csd-role-label'))return;var r=b.roles.filter(function(x){return !skip[x];});if(!r.length)return;"
        "var li=document.createElement('li');li.id='csd-role-label';li.className='nav-item';"
        "li.style.cssText='display:flex;align-items:center;padding:0 10px;font-size:12px;color:#1f3a5f;font-weight:600;white-space:nowrap;max-width:240px;overflow:hidden;text-overflow:ellipsis';"
        "li.title=r.join(', ');li.textContent=r.slice(0,2).join(' / ')+(r.length>2?' +'+(r.length-2):'');nav.insertBefore(li,nav.firstChild);}"
        "if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',put);else put();})();"
        # Phone bottom bar (desk only, width up to 768px) and a greeting under the title of every Home page.
        "(function(){function bar(){if(!window.frappe||!frappe.boot||!frappe.boot.user||window.innerWidth>768||document.getElementById('csd-bottom-nav'))return;"
        "var n=document.createElement('nav');n.id='csd-bottom-nav';n.setAttribute('aria-label','Main');"
        "var items=[['Home','/app'],['My work','/app/workflow-action?status=Open'],['Search',''],['Profile','/app/user/'+encodeURIComponent(frappe.session.user)]];"
        "items.forEach(function(x){var a=document.createElement('a');a.textContent=x[0];if(x[1])a.href=x[1];else{a.href='#';a.addEventListener('click',function(e){e.preventDefault();"
        "var i=document.querySelector('.navbar .search-bar input, #navbar-search');if(i){i.focus();}});}n.appendChild(a);});"
        "document.body.appendChild(n);document.body.classList.add('csd-has-bottom-nav');}"
        "function greet(){var t=document.querySelector('.page-head .title-text');if(!t||!/home$/i.test((t.textContent||'').trim()))return;"
        "if(document.getElementById('csd-greeting')||!window.frappe||!frappe.boot||!frappe.boot.user)return;"
        "var h=new Date().getHours();var g=h<12?'Good morning':h<17?'Good afternoon':'Good evening';"
        "var nm=(frappe.boot.user.first_name||frappe.session.user_fullname||'').split(' ')[0];"
        "var d=document.createElement('div');d.id='csd-greeting';d.textContent=g+(nm?', '+nm:'');var ed=document.querySelector('.codex-editor');if(!ed)return;ed.parentNode.insertBefore(d,ed);}"
        "function tick(){try{bar();greet();}catch(e){}}"
        "var iv=setInterval(tick,700);setTimeout(function(){clearInterval(iv);setInterval(tick,3000);},20000);"
        "window.addEventListener('resize',tick);})();"
    )
    frappe.local.response.filename = "csd_pwa.js"
    frappe.local.response.filecontent = js.encode("utf-8")
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "inline"
