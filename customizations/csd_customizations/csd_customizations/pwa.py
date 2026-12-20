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
    )
    frappe.local.response.filename = "csd_pwa.js"
    frappe.local.response.filecontent = js.encode("utf-8")
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "inline"
