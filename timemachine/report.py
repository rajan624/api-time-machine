import html

from timemachine.models import Replay

COLORS = {"breaking": "#b42318", "suspicious": "#b54708", "safe": "#067647", "same": "#475467"}


def _changes(r: dict) -> str:
    return "<br>".join(html.escape(f"{c['kind']} {c['path']}: {c['old']} -> {c['new']}") for c in r["changes"])


def render_html(rp: Replay, rows: list[dict]) -> str:
    esc = html.escape
    trs = "".join(
        f"<tr><td>{esc(r['method'])} {esc(r['path'])}</td><td>{r['old_status']} &rarr; {r['new_status']}</td>"
        f"<td style='color:{COLORS[r['verdict']]};font-weight:600'>{r['verdict']}</td>"
        f"<td>{_changes(r)}</td></tr>"
        for r in rows if r["verdict"] != "same"
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Replay #{rp.id}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#101828}}
table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border-bottom:1px solid #eaecf0;padding:6px;text-align:left;vertical-align:top}}
pre{{white-space:pre-wrap;background:#f9fafb;padding:1rem;border-radius:8px}}</style></head><body>
<h1>API Time Machine: replay #{rp.id}</h1>
<p>Session <b>{esc(rp.session)}</b> replayed against <b>{esc(rp.target_url)}</b>: {rp.total} requests in {rp.duration_s}s.
<b style="color:{COLORS['breaking']}">{rp.breaking} breaking</b>, {rp.suspicious} suspicious, {rp.safe} safe.</p>
<h2>Summary ({esc(rp.summary_mode or '')})</h2><pre>{esc(rp.summary or '')}</pre>
<h2>Requests with differences</h2><table><tr><th>Request</th><th>Status</th><th>Verdict</th><th>Changes</th></tr>{trs}</table>
</body></html>"""
