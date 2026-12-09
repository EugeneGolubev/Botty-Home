#!/usr/bin/env python3
"""Botty Home: список веб-ресурсов домашней сети -> HTML-файл и дашборд HA «Ссылки».

  python3 links/make_links.py --hosts links/hosts.local.json \
      --html "<папка>/home-links.html" --ha links/out/botty_links.yaml [--probe]

catalog.json (в git) — ресурсы с псевдонимами адресов; hosts.local.json (вне git) — реальные адреса,
дополнительные ресурсы (общие папки) и поправки. --probe проверяет TCP-порты с той машины, где запущен
скрипт, и пишет результат в HTML. Только stdlib, Python 3.8+.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import socket
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORTS = {"http": 80, "https": 443, "smb": 445, "rdp": 3389, "vnc": 5900, "ssh": 22}
ACCESS = {
    "lan": ("из дома", "Доступно из домашней сети"),
    "tailnet": ("Tailscale", "Доступно через Tailscale, в том числе вне дома"),
    "local": ("только на узле", "Открывается только на самом узле (127.0.0.1)"),
    "n01": ("только с berry", "Брандмауэр пропускает только berry"),
    "internal": ("внутри Docker", "Порт не опубликован наружу"),
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fill(s, addr):
    if s is None:
        return None
    out = re.sub(r"\{(\w+)\}", lambda m: addr.get(m.group(1), m.group(0)), s)
    return out


def build(catalog, local):
    addr = local.get("addr", {})
    override = local.get("override", {})
    hosts = []
    for h in catalog["hosts"]:
        h = dict(h, addr=fill(h["addr"], addr))
        hosts.append(h)
    res = []
    for r in catalog["resources"] + local.get("extra", []):
        r = dict(r)
        r.update(override.get(f"{r['host']}/{r['name']}", {}))
        r["url"] = fill(r.get("url"), addr)
        r["note"] = fill(r.get("note"), addr)
        res.append(r)
    missing = sorted({m for r in res for m in re.findall(r"\{(\w+)\}", r["url"] or "")})
    return hosts, res, missing


def unc(url):
    """smb://host/share/path -> \\\\host\\share\\path"""
    u = urlsplit(url)
    return "\\\\" + u.hostname + u.path.replace("/", "\\")


def probe(res, timeout, here=None):
    for r in res:
        url = r.get("url")
        if not url or "{" in url or r["access"] == "internal":
            continue
        if r["access"] == "local" and r["host"] != here:
            continue
        u = urlsplit(url)
        port = u.port or DEFAULT_PORTS.get(u.scheme)
        if not (u.hostname and port):
            continue
        try:
            with socket.create_connection((u.hostname, port), timeout=timeout):
                r["probe"] = True
        except OSError:
            r["probe"] = False


def browser_href(url):
    s = urlsplit(url).scheme
    if s == "smb":
        u = urlsplit(url)
        return "file://" + u.hostname + u.path  # Windows: открывается в Проводнике/браузере
    if s in ("http", "https", "rdp", "vnc", "ssh"):
        return url
    return None


def render_html(hosts, res, generated, probed_from):
    e = html.escape
    rows_by_host = {h["id"]: [] for h in hosts}
    for r in res:
        rows_by_host.setdefault(r["host"], []).append(r)
    parts = []
    for h in hosts:
        items = rows_by_host.get(h["id"], [])
        if not items:
            continue
        rows = []
        for r in items:
            url = r.get("url")
            if url:
                href = browser_href(url)
                shown = unc(url) if url.startswith("smb://") else url
                link = (f'<a href="{e(href)}" target="_blank" rel="noopener">{e(shown)}</a>' if href
                        else f"<code>{e(shown)}</code>")
                link += f' <button class="cp" data-v="{e(shown)}" title="Скопировать">⧉</button>'
                if url.startswith("smb://"):
                    link += f'<div class="alt">{e(url)}</div>'
            else:
                link = '<span class="muted">—</span>'
            acc_short, acc_long = ACCESS.get(r["access"], (r["access"], ""))
            if "probe" in r:
                st = ('<span class="b ok">отвечает</span>' if r["probe"]
                      else '<span class="b bad">нет ответа</span>')
            elif r.get("verified"):
                st = f'<span class="b ok2">проверено {e(r["verified"])}</span>'
            else:
                st = '<span class="b warn">не проверено</span>'
            note = e(r.get("note") or "")
            rows.append(
                f'<tr><td class="n">{e(r["name"])}<div class="src">{e(r.get("src", ""))}</div></td>'
                f'<td class="u">{link}</td><td><span class="b acc-{e(r["access"])}" title="{e(acc_long)}">'
                f'{e(acc_short)}</span></td><td>{st}</td><td class="note">{note}</td></tr>')
        parts.append(
            f'<section><h2>{e(h["title"])} <span class="addr">{e(h["addr"])}</span></h2>'
            f'<p class="about">{e(h.get("about", ""))}</p><table><thead><tr><th>Ресурс</th><th>Адрес</th>'
            f'<th>Доступ</th><th>Статус</th><th>Примечание</th></tr></thead><tbody>{"".join(rows)}</tbody></table></section>')
    probe_line = (f"Проверка портов: {e(probed_from)}, {e(generated)}." if probed_from
                  else "Порты при генерации не проверялись; статус — по документам проекта.")
    legend = " ".join(f'<span class="b acc-{k}">{e(v[0])}</span> {e(v[1])}.' for k, v in ACCESS.items())
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Botty Home — ресурсы домашней сети</title>
<style>
:root{{--bg:#f6f7f9;--fg:#1d2330;--card:#fff;--muted:#6b7280;--line:#e5e7eb;--a:#0b62d6}}
@media(prefers-color-scheme:dark){{:root{{--bg:#111418;--fg:#e6e8eb;--card:#1a1f26;--muted:#9aa3ad;--line:#2a313a;--a:#6aa8ff}}}}
body{{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:1150px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:24px;margin:0 0 4px}} .meta{{color:var(--muted);margin:0 0 16px}}
input{{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font-size:15px;margin-bottom:16px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:0 0 16px}}
h2{{font-size:18px;margin:0}} .addr{{font:13px ui-monospace,Consolas,monospace;color:var(--muted);margin-left:6px}}
.about{{color:var(--muted);margin:4px 0 10px}}
table{{width:100%;border-collapse:collapse}} th{{text-align:left;font-weight:600;color:var(--muted);font-size:13px}}
th,td{{padding:7px 8px;border-top:1px solid var(--line);vertical-align:top}}
td.u{{font:13px ui-monospace,Consolas,monospace;word-break:break-all}} a{{color:var(--a);text-decoration:none}} a:hover{{text-decoration:underline}}
.src,.alt{{color:var(--muted);font-size:12px}} .note{{color:var(--muted);font-size:13px}} .muted{{color:var(--muted)}}
.b{{display:inline-block;font-size:12px;padding:1px 7px;border-radius:999px;border:1px solid var(--line);white-space:nowrap}}
.ok{{background:#d9f5e3;color:#0b6b33;border-color:#a7e3bd}} .ok2{{color:#0b6b33}} .bad{{background:#fde2e1;color:#9b1c1c;border-color:#f6b4b1}} .warn{{background:#fff4d6;color:#8a5a00;border-color:#f3d48a}}
.acc-tailnet{{color:#6b3fd6}} .acc-local,.acc-internal{{color:var(--muted)}} .acc-n01{{color:#b4560b}}
.cp{{border:0;background:none;color:var(--muted);cursor:pointer;font-size:13px;padding:0 2px}}
.legend{{color:var(--muted);font-size:13px;margin-top:8px}}
@media(max-width:760px){{th:nth-child(5),td:nth-child(5){{display:none}}}}
</style></head><body><main>
<h1>Botty Home — ресурсы домашней сети</h1>
<p class="meta">Сгенерировано {e(generated)} скриптом links/make_links.py. {probe_line}</p>
<input id="q" placeholder="Фильтр: имя, адрес, порт…" autofocus>
{"".join(parts)}
<p class="legend">{legend} Общие папки: ссылка file:// открывается в Проводнике Windows; на Mac/iPhone используйте smb://.</p>
</main><script>
document.getElementById('q').addEventListener('input',function(){{var q=this.value.toLowerCase();
document.querySelectorAll('section').forEach(function(s){{var n=0;s.querySelectorAll('tbody tr').forEach(function(r){{
var v=r.textContent.toLowerCase().indexOf(q)>=0;r.style.display=v?'':'none';if(v)n++}});s.style.display=n?'':'none'}})}});
document.querySelectorAll('.cp').forEach(function(b){{b.addEventListener('click',function(){{
navigator.clipboard&&navigator.clipboard.writeText(b.dataset.v);b.textContent='✓';setTimeout(function(){{b.textContent='⧉'}},1200)}})}});
</script></body></html>
"""


def render_ha(catalog, hosts, res, generated):
    """YAML-дашборд HA: ровная сетка кнопок-ссылок по группам + карточка «Адреса и папки».

    В HA попадают только ссылки, которые открываются из браузера дома или через Tailscale (поле "ha" в каталоге).
    Служебные адреса (127.0.0.1, «только с berry», SSH, RDP) остаются в HTML.
    """
    q = lambda x: json.dumps(x, ensure_ascii=False)
    L = ["# Сгенерировано links/make_links.py " + generated + ". Не править вручную — перегенерировать.",
         "title: Ссылки", "views:", "  - title: Ссылки", "    path: links", "    icon: mdi:link-variant",
         "    type: sections", "    max_columns: 4", "    sections:"]
    for grp in catalog.get("ha_groups", []):
        items = [r for r in res if (r.get("ha") or {}).get("group") == grp["id"] and r.get("url")
                 and r["url"].startswith(("http://", "https://"))]
        if not items:
            continue
        L += ["      - type: grid", "        cards:", "          - type: heading", f"            heading: {q(grp['title'])}"]
        for r in items:
            L += ["          - type: button", f"            name: {q(r['ha']['label'])}",
                  f"            icon: {r['ha'].get('icon', 'mdi:link')}", "            show_state: false",
                  "            tap_action:", "              action: url", f"              url_path: {q(r['url'])}",
                  "            hold_action: {action: none}",
                  "            grid_options: {columns: 6, rows: 2}"]
    # Адреса узлов и общие папки — одной ровной таблицей
    md = ["| Узел | Адрес |", "|:--|:--|"]
    for h in hosts:
        title = h["title"].split(" (")[0]
        link = f"[{h['addr']}](http://{h['addr']}/)" if h["id"] in ("router", "slzb") else f"`{h['addr']}`"
        md.append(f"| {title} | {link} |")
    shares = [r for r in res if (r.get("url") or "").startswith("smb://")]
    if shares:
        md += ["", "| Общая папка | Windows | Mac / iPhone |", "|:--|:--|:--|"]
        for r in shares:
            name = r["name"].replace("Общая папка ", "")
            md.append(f"| {name} | `{unc(r['url'])}` | `{r['url']}` |")
    L += ["      - type: grid", "        cards:", "          - type: heading", "            heading: Адреса и общие папки",
          "          - type: markdown", "            grid_options: {columns: 12}", "            content: |"]
    L += [("              " + x).rstrip() for x in md]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--catalog", default=os.path.join(HERE, "catalog.json"))
    ap.add_argument("--hosts", default=os.path.join(HERE, "hosts.local.json"))
    ap.add_argument("--html", help="куда записать HTML")
    ap.add_argument("--ha", help="куда записать YAML дашборда HA")
    ap.add_argument("--probe", action="store_true", help="проверить TCP-порты")
    ap.add_argument("--timeout", type=float, default=1.5)
    ap.add_argument("--here", help="id узла, где запущен скрипт (pc, berry…): проверять и его 127.0.0.1")
    a = ap.parse_args()
    catalog = load(a.catalog)
    hosts, res, missing = build(catalog, load(a.hosts))
    if missing:
        print("Нет адресов для: " + ", ".join(missing), file=sys.stderr)
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    probed_from = None
    if a.probe:
        probe(res, a.timeout, a.here)
        probed_from = "с " + socket.gethostname()
        bad = [r["name"] for r in res if r.get("probe") is False]
        print(f"Проверено {sum('probe' in r for r in res)}, без ответа {len(bad)}: {', '.join(bad)}", file=sys.stderr)
    for path, text in ((a.html, a.html and render_html(hosts, res, generated, probed_from)),
                       (a.ha, a.ha and render_ha(catalog, hosts, res, generated))):
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print("Записано: " + path, file=sys.stderr)


if __name__ == "__main__":
    main()
