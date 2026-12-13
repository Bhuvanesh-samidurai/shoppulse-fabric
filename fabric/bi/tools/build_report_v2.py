"""Build page 1 of rpt_shoppulse_v2 (#172): background images, measures, visuals and the filter drawer. Owner: BI.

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
PAGE = '832d7172afa523e001d6'
RESOURCES = REPORT / 'StaticResources' / 'RegisteredResources'
NAVY, PERI, CREAM, WHITE, MUTED = '#2B2D6E', '#6C7AE0', '#FFF3EB', '#FFFFFF', '#6B6E99'
BG, DRAWER = 'bg_overview_17200001.png', 'drawer_17200002.png'
S = 2  # images are drawn at twice the canvas size

KPI_X = [24, 272, 520, 768]
CARDS = [(x, 78, 236, 118) for x in KPI_X] + [(1016, 78, 240, 118), (24, 208, 820, 300),
                                               (856, 208, 400, 488), (24, 520, 400, 176), (436, 520, 408, 176)]


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def font(size, bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/' + ('segoeuib.ttf' if bold else 'segoeui.ttf'), size * S)


def gradient(w, h, a, b):
    base = Image.new('RGB', (2, 2))
    mid = tuple((x + y) // 2 for x, y in zip(rgb(a), rgb(b)))
    base.putdata([rgb(a), mid, mid, rgb(b)])
    return base.resize((w * S, h * S), Image.BILINEAR).convert('RGBA')


def background():
    img = gradient(1280, 720, CREAM, '#F1EFFF')
    shadow = Image.new('RGBA', img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(shadow)
    for x, y, w, h in CARDS:
        draw.rounded_rectangle([x * S, (y + 7) * S, (x + w) * S, (y + h + 7) * S], 16 * S, fill=rgb(NAVY) + (34,))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(11 * S)))
    draw = ImageDraw.Draw(img)
    for x, y, w, h in CARDS:
        draw.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], 16 * S, fill=WHITE)

    def text(x, y, s, size, colour=NAVY, bold=False):
        draw.text((x * S, y * S), s, font=font(size, bold), fill=colour)

    text(28, 14, 'Executive overview', 26, bold=True)
    text(28, 50, 'Sales and delivery health · latest complete month against the month before', 12, MUTED)
    text(1140, 113, 'OTIF', 16, bold=True)
    text(1140, 138, 'on time and', 11, MUTED)
    text(1140, 154, 'in full', 11, MUTED)
    img.convert('RGB').save(RESOURCES / BG)


def drawer_image():
    img = gradient(290, 720, NAVY, '#97A3F0')
    draw = ImageDraw.Draw(img)

    def text(y, s, size=11, bold=False, x=22):
        draw.text((x * S, y * S), s, font=font(size, bold), fill=WHITE)

    text(20, 'Filters', 20, True)
    text(52, 'Narrow the page by date, place or carrier.')
    for y, label in [(92, 'DATE RANGE'), (204, 'CARRIER'), (296, 'STATE'), (388, 'CATEGORY'), (500, 'ORDERS BY MONTH')]:
        text(y, label, 11, True)
    img.convert('RGB').save(RESOURCES / DRAWER)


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
VAR p = [OTIF %]
VAR arc = FORMAT(COALESCE(p, 0) * 251.3, "0.0")
RETURN
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><circle cx='50' cy='50' r='40' fill='none' stroke='%23ECEBFA' stroke-width='11'/><circle cx='50' cy='50' r='40' fill='none' stroke='%236C7AE0' stroke-width='11' stroke-linecap='round' stroke-dasharray='" & arc & " 252' transform='rotate(-90 50 50)'/><text x='50' y='57' text-anchor='middle' font-family='Segoe UI' font-size='21' font-weight='700' fill='%232B2D6E'>" & IF(ISBLANK(p), "–", FORMAT(p * 100, "0") & "%25") & "</text></svg>"'''

METRIC = 'SELECTEDVALUE(\'Trend Metric\'[Metric], "GMV net")'


def measure(name, doc, body, extra=()):
    lines = '\n'.join('\t\t\t' + line for line in body.strip().split('\n'))
    return f"\t/// {doc}\n\tmeasure '{name}' = ```\n{lines}\n\t\t\t```\n" + ''.join(f'\t\t{e}\n' for e in extra)


def model():
    measures = MODEL / 'tables' / '_Measures.tmdl'
    text = measures.read_text(encoding='utf-8')
    if "'OTIF Ring'" not in text:
        image = ('displayFolder: Report graphics', 'dataCategory: ImageUrl')
        blocks = [
            measure('Spark GMV Net', 'Monthly GMV net as a small line (SVG) for the report cards (#172)', SPARK.format(m='GMV Net', c='%236C7AE0'), image),
            measure('Spark GMV Gross', 'Monthly GMV gross as a small line (SVG) for the report cards (#172)', SPARK.format(m='GMV Gross', c='%236C7AE0'), image),
            measure('Spark Orders', 'Monthly orders as a small line (SVG) for the report cards (#172)', SPARK.format(m='Orders', c='%236C7AE0'), image),
            measure('Spark Orders Light', 'Monthly orders as a white line (SVG) for the filter drawer (#172)', SPARK.format(m='Orders', c='%23FFFFFF'), image),
            measure('OTIF Ring', 'OTIF % drawn as a ring (SVG) (#172)', RING, image),
            measure('Trend Value', 'The measure picked in the metric switch of the trend chart (#172)',
                    f'SWITCH({METRIC}, "Orders", [Orders], "Avg order", [Avg Order Value], [GMV Net])',
                    ('displayFolder: Report graphics', f'formatStringDefinition = SWITCH({METRIC}, "Orders", "#,0", "Avg order", "€#,0.00", "€#,0")')),
        ]
        for name in ('GMV Net', 'GMV Gross', 'Orders'):
            blocks.append(measure(f'{name} Change Colour', f'Green when {name} rose against the month before, orange when it fell (#172)',
                                  f'IF(CONTAINSSTRING([{name} vs Previous Month], "▼"), "#B34A00", "#00785A")',
                                  ('isHidden', 'displayFolder: Comparison')))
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
    def __init__(self):
        self.dir = REPORT / 'definition' / 'pages' / PAGE
        first = next((self.dir / 'visuals').glob('*/visual.json'))
        self.schema = load(first)['$schema']
        shutil.rmtree(self.dir / 'visuals')
        self.n = 0
        self.drawer = {}

    def add(self, vtype, pos, *, roles=None, objects=None, title=None, alt='', vco=None, sync=None, drawer=False, sort=None, z=None):
        self.n += 1
        vid = f'172a{self.n:016d}'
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
        if drawer:
            out['isHidden'] = True
            self.drawer[vid] = vtype
        dump(self.dir / 'visuals' / vid / 'visual.json', out)
        return vid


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


def report():
    register = load(REPORT / 'definition' / 'report.json')
    for pack in register['resourcePackages']:
        if pack['name'] == 'RegisteredResources':
            pack['items'] = [i for i in pack['items'] if i['type'] != 'Image'] + [{'name': n, 'path': n, 'type': 'Image'} for n in (BG, DRAWER)]
    register['objects'] = {**register.get('objects', {}), 'outspacePane': props(expanded=yes(False), visible=yes(False))}
    dump(REPORT / 'definition' / 'report.json', register)

    page = Page()
    meta = load(page.dir / 'page.json')
    meta['objects'] = {
        'background': props(image={'image': {'name': word(BG), 'url': resource(BG), 'scaling': word('Fit')}}, transparency=num(0)),
        'outspace': props(color=colour(CREAM), transparency=num(0)),
    }
    dump(page.dir / 'page.json', meta)

    # header
    warehouses = page.add('advancedSlicerVisual', (632, 20, 496, 48), roles={'Values': [col('Warehouse', 'Warehouse Name', active=True)]},
             objects=pills(), sync='s-wh', alt='Filter: warehouse. Nothing selected means all warehouses')
    only_real = {'name': 'Filter172000000000000000001', 'type': 'Categorical', 'howCreated': 'User',
                 'field': field('Warehouse', 'Warehouse Code'),
                 'filter': {'Version': 2, 'From': [{'Name': 'w', 'Entity': 'Warehouse', 'Type': 0}], 'Where': [{'Condition': {'In': {
                     'Expressions': [{'Column': {'Expression': {'SourceRef': {'Source': 'w'}}, 'Property': 'Warehouse Code'}}],
                     'Values': [[{'Literal': {'Value': f"'{code}'"}}] for code in ('HAM', 'DOR', 'MUC')]}}}]}}
    path = page.dir / 'visuals' / warehouses / 'visual.json'
    dump(path, {**load(path), 'filterConfig': {'filters': [only_real]}})
    page.add('actionButton', (1144, 26, 112, 36), objects=button('☰  Filters', NAVY, WHITE),
             vco=to_bookmark('filtersOpen'), alt='Open the filters')

    # KPI cards
    cards = [('GMV Net', 'GMV net', 'Spark GMV Net'), ('GMV Gross', 'GMV gross', 'Spark GMV Gross'),
             ('Orders', 'Orders', 'Spark Orders'), ('Return Rate', 'Return rate', None)]
    for x, (name, label, spark) in zip(KPI_X, cards):
        change = f'{name} vs Previous Month'
        tone = {'solid': {'color': {'expr': m(f'{name} Change Colour')}}} if spark else colour(MUTED)
        value = {'fontSize': num(26), 'labelDisplayUnits': lit('1D'), 'fontColor': colour(NAVY)}
        if name.startswith('GMV'):
            value['labelPrecision'] = lit('0L')
        page.add('cardVisual', (x + 10, 86, 168, 104), roles={'Data': [meas(name)]},
                 objects={'label': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                          'outline': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                          'fillCustom': [{'properties': {'show': yes(False)}, 'selector': {'id': 'default'}}],
                          'value': [{'properties': value, 'selector': {'id': 'default'}}]},
                 title=label, alt=f'{label}, with the latest complete month against the month before',
                 vco={'subTitle': props(show=yes(), text={'expr': m(change)}, fontColor=tone, fontSize=num(10))})
        if spark:
            page.add('image', (x + 150, 140, 78, 44), alt=f'{label} by month',
                     objects={'image': props(sourceType=word('imageData'), sourceField={'expr': m(spark)})},
                     vco={'visualHeader': props(show=yes(False))})
    page.add('image', (1030, 90, 96, 96), alt='OTIF rate drawn as a ring',
             objects={'image': props(sourceType=word('imageData'), sourceField={'expr': m('OTIF Ring')})},
             vco={'visualHeader': props(show=yes(False))})

    # trend with metric switch
    months = [col('Date', 'Year', active=True), col('Date', 'Month Name', active=True)]
    by_month = {'sort': [{'field': p['field'], 'direction': 'Ascending'} for p in months], 'isDefaultSort': False}
    axes = {'categoryAxis': props(axisType=word('Categorical'), showAxisTitle=yes(False), fontSize=num(10), concatenateLabels=yes(False)),
            'valueAxis': props(showAxisTitle=yes(False), fontSize=num(10), gridlineShow=yes(False))}
    page.add('advancedSlicerVisual', (552, 214, 280, 44), roles={'Values': [col('Trend Metric', 'Metric', active=True)]},
             objects=pills({'selection': props(strictSingleSelect=yes())}), alt='Choose what the trend chart shows')
    page.add('lineChart', (38, 252, 794, 248), roles={'Category': months, 'Y': [meas('Trend Value')]}, sort=by_month,
             objects={**axes, 'lineStyles': props(strokeWidth=lit('3L'), lineChartType=word('smooth'), areaShow=yes(), showMarker=yes()),
                      'dataPoint': props(defaultColor=colour(PERI))},
             alt='Line chart by month of the chosen measure')
    page.add('textbox', (38, 218, 260, 30), objects={'general': [{'properties': {'paragraphs': [
        {'textRuns': [{'value': 'Trend by month', 'textStyle': {'fontWeight': 'bold', 'fontSize': '11pt', 'color': NAVY}}]}]}}]})

    # categories, return rate, warehouses
    gmv = {'field': m('GMV Net'), 'direction': 'Descending'}
    page.add('clusteredBarChart', (870, 218, 376, 470), roles={'Category': [col('Product', 'Category EN', active=True)], 'Y': [meas('GMV Net')]},
             sort={'sort': [gmv], 'isDefaultSort': False}, title='Top categories by GMV net', alt='Product categories ranked by net merchandise value',
             objects={'labels': props(show=yes(), fontSize=num(10), color=colour(NAVY)),
                      'categoryAxis': props(showAxisTitle=yes(False), fontSize=num(10)),
                      'valueAxis': props(show=yes(False), gridlineShow=yes(False)),
                      'dataPoint': props(defaultColor=colour(PERI))})
    page.add('lineChart', (36, 528, 376, 160), roles={'Category': months, 'Y': [meas('Return Rate')]}, sort=by_month,
             objects={**axes, 'lineStyles': props(strokeWidth=lit('3L'), showMarker=yes()), 'dataPoint': props(defaultColor=colour('#D55E00'))},
             title='Return rate by month', alt='Line chart of returned items per order line by month')
    page.add('donutChart', (448, 528, 384, 160), roles={'Category': [col('Warehouse', 'Warehouse Name', active=True)], 'Y': [meas('GMV Net')]},
             title='GMV net by warehouse', alt='Share of net merchandise value by warehouse',
             objects={'slices': props(innerRadiusRatio=lit('72L')),
                      'labels': props(show=yes(), labelStyle=word('Percent of total'), fontSize=num(10), color=colour(NAVY)),
                      'legend': props(show=yes(), position=word('Right'), fontSize=num(9), showTitle=yes(False))})

    # filter drawer: hidden until the Filters button applies the bookmark
    hide_header = {'visualHeader': props(show=yes(False))}
    white = {**hide_header, 'background': props(show=yes(), color=colour(WHITE), transparency=num(0)),
             'border': props(show=yes(True), color=colour(WHITE), radius=num(10)),
             'padding': props(top=num(4), bottom=num(4), left=num(8), right=num(8))}
    page.add('image', (990, 0, 290, 720), drawer=True, alt='Filter panel',
             objects={'general': props(imageUrl=resource(DRAWER))}, vco=hide_header)
    page.add('actionButton', (1232, 18, 32, 32), drawer=True, objects=button('✕', WHITE, NAVY), vco=to_bookmark('filtersClosed'), alt='Close the filters')

    def dropdown(y, h, table, column, mode, sync, label):
        page.add('slicer', (1010, y, 250, h), drawer=True, roles={'Values': [col(table, column, active=True)]}, sync=sync, vco=white,
                 alt=f'Filter: {label}', objects={'data': props(mode=word(mode)), 'header': props(show=yes(False))})

    dropdown(110, 80, 'Date', 'Date', 'Between', 's-date', 'date range')
    dropdown(224, 60, 'Carrier', 'Carrier Name', 'Dropdown', 's-car', 'carrier')
    dropdown(316, 60, 'Geography', 'Region Name', 'Dropdown', 's-state', 'state')
    dropdown(408, 60, 'Product', 'Category EN', 'Dropdown', 's-cat', 'category')
    page.add('image', (1012, 522, 246, 104), drawer=True, alt='Orders by month',
             objects={'image': props(sourceType=word('imageData'), sourceField={'expr': m('Spark Orders Light')})}, vco=hide_header)
    bookmarks(page)


def bookmarks(page):
    folder = REPORT / 'definition' / 'bookmarks'
    if folder.exists():
        shutil.rmtree(folder)
    base = 'https://developer.microsoft.com/json-schemas/fabric/item/report/definition'
    names = [('filtersOpen', 'Filters open', False), ('filtersClosed', 'Filters closed', True)]
    for name, label, hidden in names:
        states = {vid: {'singleVisual': {'visualType': vtype, 'objects': {}, **({'display': {'mode': 'hidden'}} if hidden else {})}}
                  for vid, vtype in page.drawer.items()}
        dump(folder / f'{name}.bookmark.json', {
            '$schema': f'{base}/bookmark/1.4.0/schema.json', 'displayName': label, 'name': name,
            'options': {'targetVisualNames': list(page.drawer), 'applyOnlyToTargetVisuals': True, 'suppressData': True},
            'explorationState': {'version': '1.3', 'activeSection': PAGE, 'sections': {PAGE: {'visualContainers': states}}}})
    dump(folder / 'bookmarks.json', {'$schema': f'{base}/bookmarksMetadata/1.0.0/schema.json', 'items': [{'name': n} for n, _, _ in names]})


if __name__ == '__main__':
    theme_file = RESOURCES / 'ShopPulseApp.json'
    theme = load(theme_file)
    theme['visualStyles']['*']['*']['background'] = [{'show': False}]
    dump(theme_file, theme)
    background()
    drawer_image()
    model()
    report()
    print('page 1 built')
