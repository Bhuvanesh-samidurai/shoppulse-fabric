"""Build rpt_shoppulse_v2 (#172): background images, measures, all six pages and their filter drawers. Owner: BI.

Run from the repo root (needs Pillow and Windows' Segoe UI fonts for the images):
    python fabric/bi/tools/build_report_v2.py
"""
from __future__ import annotations

import json
import pathlib
import shutil

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BI = pathlib.Path(__file__).resolve().parents[1]
REPORT = BI / 'rpt_shoppulse_v2.Report'
MODEL = BI / 'sm_shoppulse.SemanticModel' / 'definition'
OLD = BI / 'rpt_shoppulse.Report' / 'definition' / 'pages'
EXEC, FULFIL, CARRIER, VOICE = '832d7172afa523e001d6', '185fe1ffd9e7700e32ed', '9c36da2aa8ab8522b3d8', '64fef9d704d1a772dc96'
RISK, DEMAND = 'c65757e985bac5155e8b', 'd172a0000000000000a1'
RESOURCES = REPORT / 'StaticResources' / 'RegisteredResources'
NAVY, PERI, CREAM, WHITE, MUTED = '#2B2D6E', '#6C7AE0', '#FFF3EB', '#FFFFFF', '#6B6E99'
GREEN, ORANGE = '#00785A', '#D55E00'
S = 2  # images are drawn at twice the canvas size
IMAGES = []


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def font(size, bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/' + ('segoeuib.ttf' if bold else 'segoeui.ttf'), size * S)


def gradient(w, h, a, b):
    base = Image.new('RGB', (2, 2))
    mid = tuple((x + y) // 2 for x, y in zip(rgb(a), rgb(b)))
    base.putdata([rgb(a), mid, mid, rgb(b)])
    return base.resize((w * S, h * S), Image.BILINEAR).convert('RGBA')


def background(file, title, sub, cards, notes=()):
    """Page backdrop: gradient, shadowed white cards, the page title and the captions beside rings."""
    img = gradient(1280, 720, CREAM, '#F1EFFF')
    shadow = Image.new('RGBA', img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(shadow)
    for x, y, w, h in cards:
        draw.rounded_rectangle([x * S, (y + 7) * S, (x + w) * S, (y + h + 7) * S], 16 * S, fill=rgb(NAVY) + (34,))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(11 * S)))
    draw = ImageDraw.Draw(img)
    for x, y, w, h in cards:
        draw.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], 16 * S, fill=WHITE)

    def text(x, y, s, size, colour=NAVY, bold=False):
        draw.text((x * S, y * S), s, font=font(size, bold), fill=colour)

    text(28, 14, title, 26, bold=True)
    text(28, 50, sub, 12, MUTED)
    for x, y, head, lines in notes:
        text(x, y, head, 15, bold=True)
        for i, line in enumerate(lines):
            text(x, y + 25 + 16 * i, line, 11, MUTED)
    img.convert('RGB').save(RESOURCES / file)
    IMAGES.append(file)


DRAWER_FIELDS = {
    'date': ('DATE RANGE', 'Date', 'Date', 'Between', 's-date', 80),
    'warehouse': ('WAREHOUSE', 'Warehouse', 'Warehouse Name', 'Dropdown', 's-wh', 60),
    'carrier': ('CARRIER', 'Carrier', 'Carrier Name', 'Dropdown', 's-car', 60),
    'state': ('STATE', 'Geography', 'Region Name', 'Dropdown', 's-state', 60),
    'category': ('CATEGORY', 'Product', 'Category EN', 'Dropdown', 's-cat', 60),
}


def drawer_layout(keys):
    y = 92
    for key in keys:
        label, table, column, mode, sync, h = DRAWER_FIELDS[key]
        top = y + (18 if h == 80 else 20)
        yield y, top, label, table, column, mode, sync, h
        y = top + h + 14 if h == 80 else y + 92


def drawer_image(file, keys):
    img = gradient(290, 720, NAVY, '#97A3F0')
    draw = ImageDraw.Draw(img)

    def text(y, s, size=11, bold=False, x=22):
        draw.text((x * S, y * S), s, font=font(size, bold), fill=WHITE)

    text(20, 'Filters', 20, True)
    text(52, 'Narrow the page to what you need.')
    for y, _, label, *_ in drawer_layout(keys):
        text(y, label, 11, True)
    # the close button: a white disc with a navy cross (a transparent button lies over it)
    draw.ellipse([242 * S, 18 * S, 274 * S, 50 * S], fill=WHITE)
    for a, b in (((251, 27), (265, 41)), ((265, 27), (251, 41))):
        draw.line([(a[0] * S, a[1] * S), (b[0] * S, b[1] * S)], fill=rgb(NAVY), width=3 * S)
    img.convert('RGB').save(RESOURCES / file)
    IMAGES.append(file)


# --- model --------------------------------------------------------------------------------------
SPARK = '''
VAR t = ADDCOLUMNS(SUMMARIZE('Date', 'Date'[Year], 'Date'[Month]), "v", [{m}], "k", 'Date'[Year] * 12 + 'Date'[Month])
VAR d = FILTER(t, NOT ISBLANK([v]))
VAR mn = MINX(d, [v])
VAR mx = MAXX(d, [v])
VAR k0 = MINX(d, [k])
VAR k1 = MAXX(d, [k])
VAR pts = CONCATENATEX(d, FORMAT(DIVIDE([k] - k0, k1 - k0, 0.5) * 112 + 4, "0.0") & "," & FORMAT(44 - DIVIDE([v] - mn, mx - mn, 0.5) * 38, "0.0"), " ", [k], ASC)
RETURN
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 50'><polyline fill='none' stroke='{c}' stroke-width='2.5' stroke-linejoin='round' stroke-linecap='round' points='" & pts & "'/></svg>"'''

RING = '''
VAR p = {m}
VAR arc = FORMAT(COALESCE(p, 0) * 251.3, "0.0")
RETURN
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><circle cx='50' cy='50' r='40' fill='none' stroke='%23ECEBFA' stroke-width='11'/><circle cx='50' cy='50' r='40' fill='none' stroke='{c}' stroke-width='11' stroke-linecap='round' stroke-dasharray='" & arc & " 252' transform='rotate(-90 50 50)'/><text x='50' y='57' text-anchor='middle' font-family='Segoe UI' font-size='21' font-weight='700' fill='%232B2D6E'>" & IF(ISBLANK(p), "–", FORMAT(p * 100, "0") & "%25") & "</text></svg>"'''

CHANGE = '''
VAR e = [Comparison Month End]
VAR cur = CALCULATE([{m}], DATESBETWEEN('Date'[Date], EOMONTH(e, -1) + 1, e))
VAR prev = CALCULATE([{m}], DATESBETWEEN('Date'[Date], EOMONTH(e, -2) + 1, EOMONTH(e, -1)))
RETURN
    IF(
        ISBLANK(e) || ISBLANK(cur) || ISBLANK(prev),
        "No previous month",
        FORMAT(e, "MMM") & " vs " & FORMAT(EOMONTH(e, -1), "MMM") & ": " & IF(cur >= prev, "▲ ", "▼ ") & FORMAT(ABS(DIVIDE(cur - prev, prev)), "0.0%")
    )'''

# measures with a previous-month comparison on the new pages; True = a rise is good
COMPARED = {'Avg Pick-to-Ship Hours': False, 'Avg Days Late': False, 'Orders Delivered': True,
            'Reviews': True, 'Avg Review Score': True, 'Avg Sentiment': True}
STATUSES = [('Open', ['open']), ('Picked', ['picked']), ('Packed', ['packed']), ('Shipped', ['shipped']),
            ('Delivered', ['delivered']), ('Not completed', ['failed', 'returned', 'canceled'])]

METRIC = 'SELECTEDVALUE(\'Trend Metric\'[Metric], "GMV net")'


def measure(name, doc, body, extra=()):
    lines = '\n'.join('\t\t\t' + line for line in body.strip().split('\n'))
    return f"\t/// {doc}\n\tmeasure '{name}' = ```\n{lines}\n\t\t\t```\n" + ''.join(f'\t\t{e}\n' for e in extra)


def model():
    measures = MODEL / 'tables' / '_Measures.tmdl'
    text = measures.read_text(encoding='utf-8')
    image = ('displayFolder: Report graphics', 'dataCategory: ImageUrl')
    wanted = [(f'Spark {name}', f'Monthly {name} as a small line (SVG) for the report cards (#172)', SPARK.format(m=name, c='%236C7AE0'), image)
              for name in ('GMV Net', 'GMV Gross', 'Orders', *COMPARED)]
    rings = [('OTIF Ring', '[OTIF %]', '%236C7AE0'), ('In-Full Ring', '[In-Full %]', '%23009E73'), ('On-Time Ring', '[On-Time %]', '%236C7AE0'),
             ('Negative Review Ring', '[Negative Review %]', '%23D55E00'), ('Late Probability Ring', '[Avg Late Probability]', '%23E69F00'),
             ('Positive Review Ring', 'DIVIDE(CALCULATE([Reviews], Review[Sentiment Label] = "positive"), CALCULATE([Reviews], NOT ISBLANK(Review[Sentiment Label])))', '%23009E73')]
    wanted += [(name, f'{name.removesuffix(" Ring")} share drawn as a ring (SVG) (#172)', RING.format(m=expr, c=c), image) for name, expr, c in rings]
    wanted = [(n, d, body.replace('FORMAT(p * 100, "0")', 'FORMAT(p * 100, "0.0")') if n == 'Late Probability Ring' else body, e)
              for n, d, body, e in wanted]
    wanted.append(('Trend Value', 'The measure picked in the metric switch of the trend chart (#172)',
                   f'SWITCH({METRIC}, "Orders", [Orders], "Avg order", [Avg Order Value], [GMV Net])',
                   ('displayFolder: Report graphics', f'formatStringDefinition = SWITCH({METRIC}, "Orders", "#,0", "Avg order", "€#,0.00", "€#,0")')))
    for name, up_is_good in COMPARED.items():
        wanted.append((f'{name} vs Previous Month', f'{name} in the latest complete month against the month before (#172)',
                       CHANGE.format(m=name), ('displayFolder: Comparison',)))
    for name, up_is_good in {'GMV Net': True, 'GMV Gross': True, 'Orders': True, **COMPARED}.items():
        bad = '▼' if up_is_good else '▲'
        wanted.append((f'{name} Change Colour', f'Green when {name} moved the good way against the month before, orange otherwise (#172)',
                       f'IF(CONTAINSSTRING([{name} vs Previous Month], "{bad}"), "#B34A00", "#00785A")', ('isHidden', 'displayFolder: Comparison')))
    for label, values in STATUSES:
        keys = ', '.join(f'"{v}"' for v in values)
        wanted.append((f'Status {label}', f'Delivery orders with status {", ".join(values)}, for the status strip (#172)',
                       f'CALCULATE(COUNTA(Delivery[Order ID]), KEEPFILTERS(Delivery[Delivery Status] IN {{{keys}}})) + 0',
                       ('formatString: #,0', 'displayFolder: Report graphics')))
    blocks = [measure(*w) for w in wanted if f"measure '{w[0]}'" not in text]
    if blocks:
        at = text.index('\n\tcolumn ')
        measures.write_text(text[:at].rstrip('\n') + '\n\n' + '\n'.join(blocks) + text[at:], encoding='utf-8', newline='\n')
    table = MODEL / 'tables' / 'Trend Metric.tmdl'
    table.write_text('''/// Choices of the metric switch on the report's trend chart (#172). Not related to any table.
table 'Trend Metric'

	column Metric
		dataType: string
		summarizeBy: none
		sortByColumn: Order
		sourceColumn: [Metric]

	column Order
		dataType: int64
		isHidden
		summarizeBy: none
		sourceColumn: [Order]

	partition 'Trend Metric' = calculated
		mode: import
		source = DATATABLE("Metric", STRING, "Order", INTEGER, {{"GMV net", 1}, {"Orders", 2}, {"Avg order", 3}})
''', encoding='utf-8', newline='\n')
    top = MODEL / 'model.tmdl'
    content = top.read_text(encoding='utf-8')
    if 'ref table _Measures' in content and "ref table 'Trend Metric'" not in content:
        top.write_text(content.replace('ref table _Measures', "ref table _Measures\nref table 'Trend Metric'"), encoding='utf-8', newline='\n')


# --- report -------------------------------------------------------------------------------------
def load(p):
    return json.loads(p.read_text(encoding='utf-8'))


def dump(p, o):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(o, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


def lit(v):
    return {'expr': {'Literal': {'Value': v}}}


def yes(v=True):
    return lit('true' if v else 'false')


def word(s):
    return lit(f"'{s}'")


def num(n):
    return lit(f'{n}D')


def colour(c):
    return {'solid': {'color': word(c)}}


def field(table, name, kind='Column'):
    return {kind: {'Expression': {'SourceRef': {'Entity': table}}, 'Property': name}}


def m(name):
    return field('_Measures', name, 'Measure')


def proj(expr, table, name, **more):
    return {'field': expr, 'queryRef': f'{table}.{name}', 'nativeQueryRef': name, **more}


def meas(name):
    return proj(m(name), '_Measures', name)


def col(table, name, **more):
    return proj(field(table, name), table, name, **more)


def props(**kw):
    return [{'properties': kw}]


def per_state(**states):
    return [{'properties': p, 'selector': {'id': s}} for s, p in states.items()]


def resource(name):
    return {'expr': {'ResourcePackageItem': {'PackageName': 'RegisteredResources', 'PackageType': 1, 'ItemName': name}}}


class Page:
    def __init__(self, pid, name, schema):
        self.pid = pid
        self.dir = REPORT / 'definition' / 'pages' / pid
        self.schema = schema
        if (self.dir / 'visuals').exists():
            shutil.rmtree(self.dir / 'visuals')
        self.n = 0
        self.drawer = {}
        self.name = name

    def add(self, vtype, pos, *, roles=None, objects=None, title=None, alt='', vco=None, sync=None, drawer=False, sort=None, z=None, only=None, filters=None):
        self.n += 1
        vid = f'172{self.pid[:4]}{self.n:013d}'
        x, y, w, h = pos
        z = z or (20000 if drawer else 1000) + self.n * 10
        visual = {'visualType': vtype}
        if roles:
            visual['query'] = {'queryState': {r: {'projections': p} for r, p in roles.items()}}
            if sort:
                visual['query']['sortDefinition'] = sort
        if objects:
            visual['objects'] = objects
        if sync:
            visual['syncGroup'] = {'groupName': sync, 'fieldChanges': True, 'filterChanges': True}
        box = {'background': props(show=yes(False)), 'border': props(show=yes(False)), 'dropShadow': props(show=yes(False)),
               'padding': props(top=num(0), bottom=num(0), left=num(0), right=num(0)),
               'title': props(show=yes(bool(title)), **({'text': word(title), 'fontColor': colour(NAVY), 'fontSize': num(13)} if title else {})),
               'subTitle': props(show=yes(False))}
        if alt:
            box['general'] = props(altText=word(alt))
        box.update(vco or {})
        visual['visualContainerObjects'] = box
        out = {'$schema': self.schema, 'name': vid, 'position': {'x': x, 'y': y, 'z': z, 'width': w, 'height': h, 'tabOrder': z}, 'visual': visual}
        if only:
            filters = [*(filters or []), keep(f'{vid[:4]}{vid[-6:]}', *only)]
        if filters:
            out['filterConfig'] = {'filters': filters}
        if drawer:
            out['isHidden'] = True
            self.drawer[vid] = vtype
        dump(self.dir / 'visuals' / vid / 'visual.json', out)
        return vid


def keep(tag, table, column, values, negate=False):
    """A visual filter that keeps (or drops) the listed values."""
    cond = {'In': {'Expressions': [{'Column': {'Expression': {'SourceRef': {'Source': 't'}}, 'Property': column}}],
                   'Values': [[{'Literal': {'Value': 'null' if v is None else f"'{v}'"}}] for v in values]}}
    if negate:
        cond = {'Not': {'Expression': cond}}
    return {'name': f'Filter172{tag}', 'type': 'Categorical', 'howCreated': 'User', 'field': field(table, column),
            'filter': {'Version': 2, 'From': [{'Name': 't', 'Entity': table, 'Type': 0}], 'Where': [{'Condition': cond}]}}


def old(vid):
    """A visual of the existing report, so filters, maps and texts stay exactly the same."""
    return load(next(OLD.glob(f'*/visuals/{vid}*/visual.json')))


def old_filters(vid):
    return [f for f in old(vid).get('filterConfig', {}).get('filters', []) if f.get('filter')]


def pills(extra=None):
    return {
        'layout': props(orientation=lit("'1'"), columnCount=lit('3L'), cellPadding=lit('6L')),
        'shapeCustomRectangle': [{'properties': {'tileShape': word('pill')}, 'selector': {'id': 'default'}}],
        'padding': per_state(default={'paddingSelection': word('Custom'), **{k: lit('0L') for k in ('topMargin', 'bottomMargin', 'leftMargin', 'rightMargin')}}),
        'outline': per_state(default={'show': yes(False)}, selected={'show': yes(False)}),
        'fillCustom': per_state(default={'show': yes(), 'fillColor': colour(WHITE), 'transparency': num(0)},
                                hover={'show': yes(), 'fillColor': colour('#ECEBFA'), 'transparency': num(0)},
                                selected={'show': yes(), 'fillColor': colour(NAVY), 'transparency': num(0)}),
        'value': per_state(default={'fontColor': colour(NAVY), 'fontSize': num(11), 'horizontalAlignment': word('center')},
                           hover={'fontColor': colour(NAVY)}, selected={'fontColor': colour(WHITE)}),
        **(extra or {}),
    }


def button(label, fill, text_colour):
    return {'icon': [{'properties': {'shapeType': word('blank')}, 'selector': {'id': 'default'}}],
            'outline': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
            'text': [{'properties': {'show': yes()}},
                     {'properties': {'text': word(label), 'fontColor': colour(text_colour), 'fontSize': num(11), 'horizontalAlignment': word('center')},
                      'selector': {'id': 'default'}}],
            'fill': [{'properties': {'show': yes()}},
                     {'properties': {'fillColor': colour(fill), 'transparency': num(0)}, 'selector': {'id': 'default'}}],
            'shape': [{'properties': {'tileShape': word('pill')}, 'selector': {'id': 'default'}}]}


def to_bookmark(name):
    return {'visualLink': props(show=yes(), type=word('Bookmark'), bookmark=word(name))}


def invisible_button():
    return {'icon': [{'properties': {'shapeType': word('blank')}, 'selector': {'id': 'default'}}],
            'outline': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
            'text': [{'properties': {'show': yes(False)}}], 'fill': [{'properties': {'show': yes(False)}}]}


HIDE_HEADER = {'visualHeader': props(show=yes(False))}


def chrome(page, drawer_keys, pill=('Warehouse', 'Warehouse Name', 's-wh', 'warehouse')):
    """Header pills, the Filters button and the hidden drawer of one page."""
    table, column, sync, label = pill
    real = (table, column, ['DHL Paket', 'DPD Deutschland', 'Hermes Germany']) if table == 'Carrier' else (table, 'Warehouse Code', ['HAM', 'DOR', 'MUC'])
    page.add('advancedSlicerVisual', (632, 20, 496, 48), roles={'Values': [col(table, column, active=True)]},
             objects=pills(), sync=sync, alt=f'Filter: {label}. Nothing selected means all', only=real)
    if not drawer_keys:  # this page takes the warehouse filter only, as its note says
        return
    page.add('actionButton', (1144, 26, 112, 36), objects=button('☰  Filters', NAVY, WHITE),
             vco=to_bookmark(f'filtersOpen{page.pid[:6]}'), alt='Open the filters')
    file = f'drawer_{"_".join(drawer_keys)}_17200002.png'
    drawer_image(file, drawer_keys)
    white = {**HIDE_HEADER, 'background': props(show=yes(), color=colour(WHITE), transparency=num(0)),
             'border': props(show=yes(True), color=colour(WHITE), radius=num(10)),
             'padding': props(top=num(4), bottom=num(4), left=num(8), right=num(8))}
    page.add('image', (990, 0, 290, 720), drawer=True, alt='Filter panel',
             objects={'general': props(imageUrl=resource(file))}, vco=HIDE_HEADER)
    page.add('actionButton', (1232, 18, 32, 32), drawer=True, objects=invisible_button(),
             vco={**to_bookmark(f'filtersClosed{page.pid[:6]}'), **HIDE_HEADER}, alt='Close the filters')
    for _, top, text, tbl, column_, mode, group, h in drawer_layout(drawer_keys):
        page.add('slicer', (1010, top, 250, h), drawer=True, roles={'Values': [col(tbl, column_, active=True)]}, sync=group, vco=white,
                 alt=f'Filter: {text.lower()}', objects={'data': props(mode=word(mode)), 'header': props(show=yes(False))})


def picture(page, pos, measure_name, alt):
    page.add('image', pos, alt=alt, vco=HIDE_HEADER,
             objects={'image': props(sourceType=word('imageData'), sourceField={'expr': m(measure_name)})})


def kpi(page, x, w, name, label, *, change=True, units=True, precision=None, size=26):
    """A headline card; with history it also has the previous-month line and the small chart."""
    value = {'fontSize': num(size), 'fontColor': colour(NAVY)}
    if units:
        value['labelDisplayUnits'] = lit('1D')
    if precision is not None:
        value['labelPrecision'] = lit(f'{precision}L')
    vco = {}
    if change:
        tone = {'solid': {'color': {'expr': m(f'{name} Change Colour')}}} if change is True else colour(MUTED)
        vco['subTitle'] = props(show=yes(), text={'expr': m(f'{name} vs Previous Month')}, fontColor=tone, fontSize=num(10))
    page.add('cardVisual', (x + 10, 86, min(168, w - 20), 104), roles={'Data': [meas(name)]}, title=label, vco=vco,
             objects={'label': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                      'outline': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                      'fillCustom': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                      'value': [{'properties': value, 'selector': {'id': 'default'}}]},
             alt=f'{label}, with the latest complete month against the month before' if change else label)
    if change is True:
        picture(page, (x + w - 86, 140, 78, 44), f'Spark {name}', f'{label} by month')


def ring(page, x, name, alt):
    picture(page, (x + 14, 90, 96, 96), name, alt)


def bar(page, pos, table, column, value, title, alt, *, vtype='clusteredBarChart', sort=None, colour_=PERI, filters=None):
    order = sort or {'field': value['field'], 'direction': 'Descending'}
    page.add(vtype, pos, roles={'Category': [col(table, column, active=True)], 'Y': [value]}, title=title, alt=alt,
             sort={'sort': [order], 'isDefaultSort': False}, filters=filters,
             objects={'labels': props(show=yes(), fontSize=num(10), color=colour(NAVY)),
                      'categoryAxis': props(showAxisTitle=yes(False), fontSize=num(10)),
                      'valueAxis': props(show=yes(False), gridlineShow=yes(False), showAxisTitle=yes(False)),
                      'dataPoint': props(defaultColor=colour(colour_))})


MONTHS = [col('Date', 'Year', active=True), col('Date', 'Month Name', active=True)]
AXES = {'categoryAxis': props(axisType=word('Categorical'), showAxisTitle=yes(False), fontSize=num(10), concatenateLabels=yes(False)),
        'valueAxis': props(showAxisTitle=yes(False), fontSize=num(10), gridlineShow=yes(False))}


def line(page, pos, values, alt, *, title=None, categories=MONTHS, area=True, colour_=PERI, smooth=True, fit=False):
    order = {'sort': [{'field': p['field'], 'direction': 'Ascending'} for p in categories], 'isDefaultSort': False}
    style = {'strokeWidth': lit('3L'), 'showMarker': yes(len(categories) > 1)}
    if smooth:
        style['lineChartType'] = word('smooth')
    if area:
        style['areaShow'] = yes()
    objects = {**AXES, 'lineStyles': props(**style)}
    if fit:
        style['showMarker'] = yes(False)
        objects['categoryAxis'] = props(axisType=word('Scalar'), showAxisTitle=yes(False), fontSize=num(10))
    if len(values) == 1:
        objects['dataPoint'] = props(defaultColor=colour(colour_))
    else:
        objects['dataPoint'] = [{'properties': {'fill': colour(c)}, 'selector': {'metadata': v['queryRef']}} for v, c in zip(values, (NAVY, PERI))]
        objects['legend'] = props(show=yes(), position=word('Top'), fontSize=num(10), showTitle=yes(False))
    page.add('lineChart', pos, roles={'Category': categories, 'Y': values}, sort=order, title=title, alt=alt, objects=objects)


def table_visual(page, pos, columns, title, alt, *, sort=None, filters=None, bars=(), totals=False):
    """columns: (projection, heading, width). Fixed widths that fit the card, so nothing scrolls sideways."""
    values = [{**p, 'displayName': heading} for p, heading, _ in columns]
    objects = {'columnWidth': [{'properties': {'value': num(w)}, 'selector': {'metadata': p['queryRef']}} for p, _, w in columns],
               'columnHeaders': props(autoSizeColumnWidth=yes(False), wordWrap=yes(), fontSize=num(10), fontColor=colour(MUTED), backColor=colour(WHITE)),
               'values': props(fontSize=num(10), wordWrap=yes(), fontColorPrimary=colour(NAVY), backColorPrimary=colour(WHITE), fontColorSecondary=colour(NAVY), backColorSecondary=colour('#F7F6FD')),
               'grid': props(gridVertical=yes(False), rowPadding=num(3)),
               'total': props(totals=yes(totals), fontSize=num(10), fontColor=colour(NAVY))}
    if bars:
        objects['columnFormatting'] = [{'properties': {'dataBars': {'positiveColor': colour(PERI), 'negativeColor': colour(ORANGE), 'axisColor': colour(WHITE), 'reverseDirection': yes(False), 'hideText': yes(False)}},
                                        'selector': {'metadata': ref}} for ref in bars]
    query_sort = {'sort': [sort], 'isDefaultSort': False} if sort else None
    page.add('tableEx', pos, roles={'Values': values}, title=title, alt=alt, objects=objects, sort=query_sort, filters=filters)


def tiles(page, pos, names, title, alt, *, size=24):
    """One card visual showing several measures side by side."""
    projections = [{**meas(n), 'displayName': label} for n, label in names]
    objects = {'label': [{'properties': {'show': yes(), 'fontSize': num(11), 'fontColor': colour(NAVY)}, 'selector': {'id': 'default'}}],
               'value': [{'properties': {'fontSize': num(size), 'fontColor': colour(NAVY), 'labelDisplayUnits': lit('1D')}, 'selector': {'id': 'default'}}],
               'outline': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
               'fillCustom': [{'properties': {'show': yes(), 'fillColor': colour('#ECEBFA'), 'transparency': num(0)}, 'selector': {'id': 'default'}}]}
    page.add('cardVisual', pos, roles={'Data': projections}, title=title, alt=alt, objects=objects)


def textbox(page, pos, runs):
    page.add('textbox', pos, objects={'general': [{'properties': {'paragraphs': [{'textRuns': runs}]}}]})


def data_limits(page):
    text = ''.join(r['value'] for p in old('21b1103a')['visual']['objects']['general'][0]['properties']['paragraphs'] for r in p['textRuns'])
    textbox(page, (24, 674, 1232, 44), [{'value': text, 'textStyle': {'fontSize': '9pt', 'color': MUTED}}])


# --- the six pages ------------------------------------------------------------------------------
def overview(page):
    cards = [(x, 78, 236, 118) for x in (24, 272, 520, 768)] + [(1016, 78, 240, 118), (24, 208, 820, 300),
             (856, 208, 400, 488), (24, 520, 400, 176), (436, 520, 408, 176)]
    background('bg_overview_17200001.png', 'Executive overview', 'Sales and delivery health · latest complete month against the month before', cards,
               [(1140, 108, 'OTIF', ['on time and', 'in full'])])
    chrome(page, ['date', 'carrier', 'state', 'category'])
    kpi(page, 24, 236, 'GMV Net', 'GMV net', precision=0)
    kpi(page, 272, 236, 'GMV Gross', 'GMV gross', precision=0)
    kpi(page, 520, 236, 'Orders', 'Orders')
    kpi(page, 768, 236, 'Return Rate', 'Return rate', change='plain')
    ring(page, 1016, 'OTIF Ring', 'OTIF rate drawn as a ring')
    page.add('advancedSlicerVisual', (552, 214, 280, 44), roles={'Values': [col('Trend Metric', 'Metric', active=True)]},
             objects=pills({'selection': props(strictSingleSelect=yes())}), alt='Choose what the trend chart shows')
    line(page, (38, 252, 794, 248), [meas('Trend Value')], 'Line chart by month of the chosen measure')
    textbox(page, (38, 218, 260, 30), [{'value': 'Trend by month', 'textStyle': {'fontWeight': 'bold', 'fontSize': '11pt', 'color': NAVY}}])
    bar(page, (870, 218, 376, 470), 'Product', 'Category EN', meas('GMV Net'), 'Top categories by GMV net', 'Product categories ranked by net merchandise value')
    line(page, (36, 528, 376, 160), [meas('Return Rate')], 'Line chart of returned items per order line by month',
         title='Return rate by month', area=False, colour_=ORANGE, smooth=False)
    page.add('donutChart', (448, 528, 384, 160), roles={'Category': [col('Warehouse', 'Warehouse Name', active=True)], 'Y': [meas('GMV Net')]},
             title='GMV net by warehouse', alt='Share of net merchandise value by warehouse',
             objects={'slices': props(innerRadiusRatio=lit('72L')),
                      'labels': props(show=yes(), labelStyle=word('Percent of total'), fontSize=num(10), color=colour(NAVY)),
                      'legend': props(show=yes(), position=word('Right'), fontSize=num(9), showTitle=yes(False))})


def fulfilment(page):
    cards = [(24, 78, 290, 118), (326, 78, 230, 118), (568, 78, 230, 118), (810, 78, 220, 118), (1042, 78, 214, 118),
             (24, 208, 1232, 190), (24, 410, 1232, 286)]
    background('bg_fulfilment_17200003.png', 'Fulfilment and warehouse', 'Speed, completeness and stock by warehouse', cards,
               [(450, 108, 'OTIF', ['on time', 'and in full']), (692, 108, 'In full', ['all items', 'shipped'])])
    chrome(page, ['date', 'carrier'])
    kpi(page, 24, 290, 'Avg Pick-to-Ship Hours', 'Pick-to-ship hours')
    ring(page, 326, 'OTIF Ring', 'OTIF rate drawn as a ring')
    ring(page, 568, 'In-Full Ring', 'In-full rate drawn as a ring')
    kpi(page, 810, 220, 'Stock On Hand', 'Stock on hand', change=False)
    kpi(page, 1042, 214, 'Stock Coverage Days', 'Stock coverage days', change=False)
    tiles(page, (38, 218, 1204, 170), [(f'Status {label}', label) for label, _ in STATUSES], 'Orders by delivery status',
          'Number of orders in each delivery status, from open to delivered', size=30)
    table_visual(page, (38, 420, 1204, 266), [(col('Warehouse', 'Warehouse Name'), 'Warehouse', 360), (meas('OTIF %'), 'OTIF %', 270),
                                             (meas('Avg Pick-to-Ship Hours'), 'Pick-to-ship hours', 270), (meas('Stock Coverage Days'), 'Coverage days', 270)],
                 'Warehouse scorecard', 'OTIF, pick-to-ship hours and stock coverage days by warehouse',
                 sort={'field': m('OTIF %'), 'direction': 'Descending'},
                 bars=('_Measures.OTIF %', '_Measures.Avg Pick-to-Ship Hours', '_Measures.Stock Coverage Days'))


def carrier(page):
    cards = [(24, 78, 300, 118), (336, 78, 260, 118), (608, 78, 260, 118),
             (24, 208, 440, 488), (476, 208, 380, 230), (868, 208, 388, 230), (476, 450, 780, 246)]
    background('bg_carrier_17200004.png', 'Carrier performance', 'Delivery reliability by carrier and state', cards,
               [(148, 108, 'On time', ['delivered by the', 'promised date'])])
    chrome(page, ['date', 'warehouse', 'state'], pill=('Carrier', 'Carrier Name', 's-car', 'carrier'))
    ring(page, 24, 'On-Time Ring', 'On-time rate drawn as a ring')
    kpi(page, 336, 260, 'Avg Days Late', 'Avg days late')
    kpi(page, 608, 260, 'Orders Delivered', 'Orders delivered')
    source = old('0902bad5')['visual']
    page.add('azureMap', (38, 218, 412, 468), roles={r: d['projections'] for r, d in source['query']['queryState'].items()},
             objects=source.get('objects'), title='Deliveries by Bundesland', alt='Map of delivered orders by German state', filters=old_filters('0902bad5'))
    bar(page, (490, 218, 352, 210), 'Carrier', 'Carrier Name', meas('On-Time %'), 'On-time % by carrier', 'On-time rate by carrier')
    bar(page, (882, 218, 360, 210), 'Carrier', 'Carrier Name', meas('Avg Days Late'), 'Avg days late by carrier', 'Average days late by carrier', colour_=ORANGE)
    heat = {'solid': {'color': {'expr': {'FillRule': {'Input': m('On-Time %'), 'FillRule': {'linearGradient2': {
        'min': {'color': {'Literal': {'Value': "'#FDEBE0'"}}}, 'max': {'color': {'Literal': {'Value': "'#AEB4EE'"}}}}}}}}}}
    source = old('f4029c27')['visual']
    page.add('pivotTable', (490, 460, 752, 226), roles={r: d['projections'] for r, d in source['query']['queryState'].items()},
             title='On-time % by state and carrier', alt='Heat map of the on-time rate by state and carrier', filters=old_filters('f4029c27'),
             objects={'columnHeaders': props(autoSizeColumnWidth=yes(), fontSize=num(10), fontColor=colour(MUTED), backColor=colour(WHITE)),
                      'rowHeaders': props(fontSize=num(10), fontColor=colour(NAVY), backColor=colour(WHITE)),
                      'grid': props(gridVertical=yes(False), rowPadding=num(2)),
                      'values': [{'properties': {'fontSize': num(10)}},
                                 {'properties': {'backColor': heat},
                                  'selector': {'data': [{'dataViewWildcard': {'matchingOption': 1}}], 'metadata': '_Measures.On-Time %'}}]})


def voice(page):
    cards = [(24, 78, 250, 118), (286, 78, 250, 118), (548, 78, 250, 118), (810, 78, 220, 118), (1042, 78, 214, 118),
             (24, 208, 760, 250), (796, 208, 460, 250), (24, 470, 500, 226), (536, 470, 720, 226)]
    background('bg_voice_17200005.png', 'Customer voice', 'Review score, sentiment and topics', cards,
               [(934, 108, 'Negative', ['share of', 'reviews']), (1166, 108, 'Positive', ['share of', 'reviews'])])
    chrome(page, ['date', 'carrier', 'category'])
    kpi(page, 24, 250, 'Reviews', 'Reviews')
    kpi(page, 286, 250, 'Avg Review Score', 'Avg review score')
    kpi(page, 548, 250, 'Avg Sentiment', 'Avg sentiment')
    ring(page, 810, 'Negative Review Ring', 'Negative review share drawn as a ring')
    ring(page, 1042, 'Positive Review Ring', 'Positive review share drawn as a ring')
    line(page, (38, 218, 732, 232), [meas('Avg Sentiment')], 'Line chart of average sentiment by month', title='Sentiment by month')
    bar(page, (810, 218, 432, 232), 'Review', 'Sentiment Label', meas('Reviews'), 'Scored reviews by sentiment', 'Number of reviews by sentiment label, without unscored reviews',
        filters=[keep('000000000000000000a001', 'Review', 'Sentiment Label', [None], True)])
    bar(page, (38, 480, 472, 208), 'Review', 'Score', meas('Reviews'), 'Score distribution', 'Number of reviews for each score',
        vtype='clusteredColumnChart', sort={'field': field('Review', 'Score'), 'direction': 'Ascending'})
    bar(page, (550, 480, 692, 208), 'Review', 'Topic', meas('Reviews'), 'Tagged reviews by topic', 'Number of reviews by topic, without untagged reviews',
        filters=[keep('000000000000000000a002', 'Review', 'Topic', [None], True)])


def late_risk(page):
    cards = [(24, 78, 290, 118), (326, 78, 290, 118), (628, 78, 290, 118), (930, 78, 326, 118), (24, 208, 330, 460), (366, 208, 890, 460)]
    background('bg_risk_17200006.png', 'Late delivery risk', 'Open orders scored by the model', cards,
               [(1054, 108, 'Avg late probability', ['across open orders'])])
    chrome(page, [])
    kpi(page, 24, 290, 'Open Orders Scored', 'Open orders scored', change=False, size=34)
    kpi(page, 326, 290, 'High-Risk Open Orders', 'High risk', change=False, size=34)
    kpi(page, 628, 290, 'Medium-Risk Open Orders', 'Medium risk', change=False, size=34)
    ring(page, 930, 'Late Probability Ring', 'Average late probability drawn as a ring')
    bar(page, (38, 218, 302, 440), 'Delivery Risk', 'Risk Band', meas('Open Orders Scored'), 'Open orders by risk band', 'Open orders by risk band',
        vtype='clusteredColumnChart', colour_=ORANGE, filters=old_filters('ed148803'))
    table_visual(page, (380, 218, 862, 440), [
        (col('Delivery Risk', 'Order ID'), 'Order', 215), (col('Delivery', 'Delivery Status'), 'Status', 62),
        (col('Warehouse', 'Warehouse Name'), 'Warehouse', 140), (col('Geography', 'Region Name'), 'State', 122),
        (col('Delivery Risk', 'Risk Band'), 'Risk', 62), (meas('Late Probability'), 'Probability', 78), (meas('Main Risk Factor'), 'Main factor', 160)],
        'Open orders most likely to be late', 'Open orders ranked by late probability, with the main risk factor',
        sort={'field': m('Late Probability'), 'direction': 'Descending'}, filters=old_filters('13871f27'), bars=('_Measures.Late Probability',))
    data_limits(page)


def demand(page):
    cards = [(24, 78, 236, 118), (272, 78, 236, 118), (520, 78, 236, 118), (768, 78, 236, 118), (1016, 78, 240, 118),
             (24, 208, 760, 242), (796, 208, 460, 460), (24, 462, 760, 206)]
    background('bg_demand_17200007.png', 'Demand and reorder', 'Next 28 days and what to restock', cards)
    chrome(page, [])
    kpi(page, 24, 236, 'Forecast Units', 'Forecast, 28 days', change=False, size=30)
    kpi(page, 272, 236, 'Forecast Units Per Day', 'Units per day', change=False, size=30)
    kpi(page, 520, 236, 'Actual Units Last 28 Days', 'Actual, last 28 days', change=False, size=30)
    kpi(page, 768, 236, 'Products To Reorder', 'Products to reorder', change=False, size=30)
    kpi(page, 1016, 240, 'Units To Order', 'Units to order', change=False, size=30)
    line(page, (38, 218, 732, 224), [meas('Actual Units'), meas('Forecast Units')], 'Units sold and forecast by day',
         title='Units sold and forecast', categories=[col('Date', 'Date', active=True)], area=False, smooth=False, fit=True)
    table_visual(page, (810, 218, 432, 440), [
        (col('Demand Forecast', 'Category EN'), 'Category', 112), (col('Warehouse', 'Warehouse Name'), 'Warehouse', 112),
        (meas('Actual Units Last 28 Days'), 'Last 28', 46), (meas('Forecast Units'), 'Next 28', 46), (meas('Forecast vs Last 28 Days %'), 'Change', 70)],
        'Last and next 28 days', 'Units sold and forecast by category and warehouse',
        sort={'field': m('Forecast Units'), 'direction': 'Descending'}, filters=old_filters('1c98fe7f'), totals=True)
    table_visual(page, (38, 472, 732, 188), [
        (col('Warehouse', 'Warehouse Name'), 'Warehouse', 132), (col('Reorder Recommendation', 'Product ID'), 'Product', 218),
        (col('Product', 'Category EN'), 'Category', 110), (col('Reorder Recommendation', 'On Hand Qty'), 'On hand', 55),
        (col('Reorder Recommendation', 'Reorder Point'), 'Reorder point', 65), (meas('Units To Order'), 'Order', 55),
        (col('Reorder Recommendation', 'Policy Source'), 'Policy', 70)],
        'Reorder list: what to order now', 'Products to reorder now with quantities',
        sort={'field': m('Units To Order'), 'direction': 'Descending'}, filters=old_filters('11770852'))
    data_limits(page)


PAGES = [(EXEC, 'Executive overview', overview), (FULFIL, 'Fulfilment and warehouse', fulfilment), (CARRIER, 'Carrier performance', carrier),
         (VOICE, 'Customer voice', voice), (RISK, 'Late delivery risk', late_risk), (DEMAND, 'Demand and reorder', demand)]


def report():
    pages_dir = REPORT / 'definition' / 'pages'
    schema = load(next(OLD.glob('*/visuals/*/visual.json')))['$schema']
    page_schema = load(pages_dir / EXEC / 'page.json')['$schema']
    built = []
    for pid, name, build in PAGES:
        page = Page(pid, name, schema)
        before = len(IMAGES)
        build(page)
        back = next(f for f in IMAGES[before:] if f.startswith('bg_'))
        dump(pages_dir / pid / 'page.json', {
            '$schema': page_schema, 'name': pid, 'displayName': name, 'displayOption': 'FitToPage', 'height': 720, 'width': 1280,
            'objects': {'background': props(image={'image': {'name': word(back), 'url': resource(back), 'scaling': word('Fit')}}, transparency=num(0)),
                        'outspace': props(color=colour(CREAM), transparency=num(0))}})
        built.append(page)

    order = load(pages_dir / 'pages.json')
    order['pageOrder'] = [pid for pid, _, _ in PAGES]
    order['activePageName'] = EXEC
    dump(pages_dir / 'pages.json', order)

    register = load(REPORT / 'definition' / 'report.json')
    for pack in register['resourcePackages']:
        if pack['name'] == 'RegisteredResources':
            pack['items'] = [i for i in pack['items'] if i['type'] != 'Image'] + [{'name': n, 'path': n, 'type': 'Image'} for n in dict.fromkeys(IMAGES)]
    register['objects'] = {**register.get('objects', {}), 'outspacePane': props(expanded=yes(False), visible=yes(False))}
    dump(REPORT / 'definition' / 'report.json', register)
    for stale in RESOURCES.glob('*.png'):
        if stale.name not in IMAGES:
            stale.unlink()
    bookmarks(built)


def bookmarks(pages):
    folder = REPORT / 'definition' / 'bookmarks'
    if folder.exists():
        shutil.rmtree(folder)
    base = 'https://developer.microsoft.com/json-schemas/fabric/item/report/definition'
    items = []
    for page in (p for p in pages if p.drawer):
        for kind, label, hidden in (('filtersOpen', 'Filters open', False), ('filtersClosed', 'Filters closed', True)):
            name = f'{kind}{page.pid[:6]}'
            states = {vid: {'singleVisual': {'visualType': vtype, 'objects': {}, **({'display': {'mode': 'hidden'}} if hidden else {})}}
                      for vid, vtype in page.drawer.items()}
            dump(folder / f'{name}.bookmark.json', {
                '$schema': f'{base}/bookmark/1.4.0/schema.json', 'displayName': f'{label}: {page.name}', 'name': name,
                'options': {'targetVisualNames': list(page.drawer), 'applyOnlyToTargetVisuals': True, 'suppressData': True},
                'explorationState': {'version': '1.3', 'activeSection': page.pid, 'sections': {page.pid: {'visualContainers': states}}}})
            items.append({'name': name})
    dump(folder / 'bookmarks.json', {'$schema': f'{base}/bookmarksMetadata/1.0.0/schema.json', 'items': items})


if __name__ == '__main__':
    theme_file = RESOURCES / 'ShopPulseApp.json'
    theme = load(theme_file)
    theme['visualStyles']['*']['*']['background'] = [{'show': False}]
    dump(theme_file, theme)
    model()
    report()
    print('pages built:', len(PAGES))
