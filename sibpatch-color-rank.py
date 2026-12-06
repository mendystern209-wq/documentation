from pathlib import Path
p=Path('/app/backend/lulu_catalog.py')
s=p.read_text()
def rep(a,b):
 global s
 if a not in s: raise SystemExit('missing '+a[:60])
 s=s.replace(a,b,1)
rep('''def _parse_colour_filters(colors):''','''def _accent_colour_text(p):
    vals = [str(x) for x in (p.get("colors") or [])[1:] if x]
    for pix in ((p.get("color_details") or {}).get("pixels") or []):
        if pix.get("role") == "accent" and pix.get("family"):
            vals.append(str(pix["family"]))
    return " ".join(vals).casefold()


def _parse_colour_filters(colors):''')
rep('''def _colour_match(p, wanted):
    if not wanted:
        return True
    all_text = _colour_text(p)
    primary = _primary_colour_text(p)
    return all((colour in primary) if role == "main" else (colour in all_text) for role, colour in wanted)
''','''def _colour_match(p, wanted):
    if not wanted:
        return True
    primary = _primary_colour_text(p)
    accent = _accent_colour_text(p)
    return all((colour in primary) if role == "main" else (colour in accent) for role, colour in wanted)


def _colour_rank(row, wanted):
    # Featured colour browsing ranks stronger visual evidence first: explicit/main-family
    # evidence before accents, then larger observed pixel share. Filtering remains exact.
    p = row[2]
    colors = [str(x).casefold() for x in (p.get("colors") or [])]
    pixels = ((p.get("color_details") or {}).get("pixels") or [])
    score = 0.0
    for role, colour in wanted:
        if role == "main":
            if colors and colors[0] == colour:
                score += 5
            for pix in pixels:
                if pix.get("family") == colour and pix.get("role") == "main":
                    score += float(pix.get("share") or 0) * 4
        else:
            if colour in colors[1:]:
                score += 4
            for pix in pixels:
                if pix.get("family") == colour and pix.get("role") == "accent":
                    score += float(pix.get("share") or 0) * 3
    return -score
''')
rep('''    if sort.startswith("price_"):
        matched.sort(key=lambda m: (m[0], m[2]["title"], m[2]["handle"]), reverse=sort == "price_desc")
''','''    if wanted_colours and sort == "featured":
        matched.sort(key=lambda m: (_colour_rank(m, wanted_colours), m[2]["title"].casefold(), m[2]["handle"]))
    if sort.startswith("price_"):
        matched.sort(key=lambda m: (m[0], m[2]["title"], m[2]["handle"]), reverse=sort == "price_desc")
''')
p.write_text(s)
print('COLOR_ROLE_RANK_OK')
