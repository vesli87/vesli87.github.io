"""Regression checks for deployment, optional integrations and SEO data."""
import json
import pathlib
import re
import tempfile
import unittest
from html.parser import HTMLParser
from urllib.parse import urlsplit
from html_tools import structured_data
from unittest.mock import patch

import core as C
import pages as PG
import render as R
import build as B
from package_site import package
from indexnow import changed_paths
from scrape_dls import localized_title
from check import foreign_names_assigned


class MainLinks(HTMLParser):
    """Links already available in the main HTML, outside closed UI."""
    void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
            'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self, page):
        super().__init__()
        self.stack = []
        self.links = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        nodes = self.stack + [(tag, attrs)]
        hidden = any('hidden' in a or
                     set(a.get('class', '').split()) & {'mega', 'cart', 'lupe'} or
                     ('tabpane' in a.get('class', '').split() and
                      'active' not in a.get('class', '').split())
                     for _, a in nodes)
        if tag == 'a' and any(t == 'main' for t, _ in nodes) and not hidden:
            self.links.append(attrs.get('href'))
        if tag not in self.void:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.stack = self.stack[:index]
                break


class GeneratorTests(unittest.TestCase):
    def test_combined_plasmafix_listing_preserves_distinct_brand_model_pairs(self):
        product = C.BY_ID['plasmafix-51']
        expected = 'SAF-FRO PlasmaFix 51 / Oerlikon PlasmaFix P+T'
        catalogue = {row['id']: row for row in B.products_json()['products']}
        self.assertEqual([(m['brand'], m['name'])
                          for m in catalogue[product['id']]['models']],
                         [('SAF-FRO', 'PlasmaFix 51'), ('Oerlikon', 'PlasmaFix P+T')])
        for lang in C.LANGS:
            with self.subTest(lang=lang):
                url, page = PG.page_product(lang, product)
                self.assertEqual(url, C.u_prod(lang, product))
                self.assertIn('<h1>' + expected + '</h1>', page)
                self.assertIn('<title>' + expected + ' · ', page)
                self.assertNotIn('Oerlikon PlasmaFix 51', page)
                self.assertIn('SAF-FRO PlasmaFix 51', C.pDesc(lang, product))
                self.assertIn('Oerlikon PlasmaFix P+T', C.pDesc(lang, product))
                self.assertIn(C.t(lang, 'prod_intro_occ_models'), page)
                self.assertNotIn('href="None"', page)
                search = next(row for row in B.search_index(lang)['products']
                              if row['i'] == product['id'])
                self.assertEqual(search['n'], expected)
                self.assertIn('saf fro plasmafix 51', search['t1'])
                self.assertIn('oerlikon plasmafix p t', search['t1'])
                schema = R.ld_catalog_item(lang, product)
                self.assertEqual(schema['name'], expected)
                self.assertEqual(schema['@type'], 'Thing')
                self.assertEqual(catalogue[product['id']]['names'][lang], expected)
                self.assertIn('SAF-FRO PlasmaFix 51', schema['description'])
                self.assertIn('Oerlikon PlasmaFix P+T', schema['description'])
                self.assertNotIn('brand', schema)
                self.assertNotIn('model', schema)
                self.assertNotIn('manufacturer', schema)
                self.assertNotIn('offers', schema)
                self.assertNotIn('availability', schema)
        self.assertEqual(C.inquiry_options()['plasmafix-51']['availability'],
                         {'confirmed_on':'2026-09-21','count':3})
        self.assertEqual([o['id'] for o in C.inquiry_options()['plasmafix-51']['options']],
                         ['unit-left','unit-centre','unit-right'])
        # Ordinary catalogue products retain their original single-brand data.
        other = R.ld_catalog_item('de', C.BY_ID['hypermig-x'])
        self.assertEqual(other['name'], 'MAHE HyperMIG X')
        self.assertEqual(catalogue['hypermig-x']['brand'], 'MAHE')
        self.assertNotIn('manufacturer', other)

    def test_foreign_brand_guard_accepts_reviewed_units_but_rejects_mahe_mixups(self):
        products = [p for p in C.P if C.pBrand(p) != C.BRAND]
        choices = C.inquiry_options()
        self.assertTrue(foreign_names_assigned(
            'MAHE PlasmaTIG und SAF-FRO PlasmaFix 51', products, choices))
        self.assertTrue(foreign_names_assigned(
            'MAHE PlasmaTIG und Oerlikon PlasmaFix 50 S', products, choices))
        for line in ('MAHE PlasmaFix 51', 'MAHE PlasmaTIG und PlasmaFix 51',
                     'MAHE PlasmaTIG und Unbekannt PlasmaFix 51',
                     'SAF-FRO PlasmaFix 51 und MAHE PlasmaFix 51',
                     'Oerlikon PlasmaFix 51', 'SAF-FRO PlasmaFix P+T'):
            self.assertFalse(foreign_names_assigned(line, products, choices), line)
        # Paired source model data remains authoritative without optional choices.
        self.assertTrue(foreign_names_assigned(
            'MAHE PlasmaTIG und SAF-FRO PlasmaFix 51', products, {}))

    def test_copy_changes_do_not_rename_published_subcategory_routes(self):
        with patch.dict(C.SUBTR['Werkstattausrüstung'], fr='Un nouveau libellé', it='Un nuovo nome'):
            self.assertEqual(C.u_sub('fr', 'zubehoer', 'Werkstattausrüstung'),
                             '/fr/produits/accessoires/equipement-atelier/')
            self.assertEqual(C.u_sub('it', 'zubehoer', 'Werkstattausrüstung'),
                             '/it/prodotti/accessori/attrezzatura-officina/')

    def test_search_suggestions_are_localized_before_javascript_runs(self):
        for lang, wanted, unwanted in [('fr', 'Chariot', 'Fahrwagen'),
                                        ('it', 'Carrello', 'Fahrwagen')]:
            page = PG.page_search(lang)[1]
            self.assertIn('>' + wanted + '</a>', page)
            self.assertNotIn('>' + unwanted + '</a>', page)
            self.assertIn(wanted, B.search_index(lang)['popular'])

    def test_reimported_document_titles_translate_generic_words_not_models(self):
        self.assertEqual(localized_title('fr', 'anleitung', 'Signiergerät HCS 1'),
                         "Mode d'emploi de l’appareil de marquage HCS 1")
        self.assertEqual(localized_title('it', 'datenblatt', 'Signiergerät HCS1'),
                         'Scheda tecnica della marcatrice HCS1')
        self.assertEqual(localized_title('de', 'datenblatt', 'Signiergerät HCS1'),
                         'Technisches Datenblatt Signiergerät HCS1')
        self.assertEqual(localized_title('fr', 'datenblatt', 'HyperMIG X CWK'),
                         'Fiche technique HyperMIG X CWK')

    def test_no_invented_manufacturer_numbers(self):
        # Exercise both absent and explicitly supplied source MPNs, even when
        # the current catalogue has no real manufacturer article numbers.
        source_with_mpn = dict(C.BY_ID['hypermig-x'], mpn='verified-test-mpn')
        for p in [*C.P, source_with_mpn]:
            data = R.ld_catalog_item('de', p)
            identifiers = data['identifier']
            if isinstance(identifiers, dict):
                identifiers = [identifiers]
            self.assertTrue(all(i['@type'] == 'PropertyValue' for i in identifiers))
            actual = {i['propertyID']: i['value'] for i in identifiers}
            expected = {'VES-TECH': p['id'].upper()}
            if p.get('mpn'):
                expected['MPN'] = p['mpn']
            self.assertEqual(actual, expected)
            self.assertEqual(len(identifiers), len(expected))
            self.assertNotIn('mpn', data)
            self.assertNotIn('sku', data)
            self.assertNotIn('offers', data)
            self.assertNotIn('price', data)

    def test_quote_only_catalogue_pages_keep_neutral_identity_without_product_snippets(self):
        def walk(value):
            if isinstance(value, dict):
                yield value
                for child in value.values():
                    yield from walk(child)
            elif isinstance(value, list):
                for child in value:
                    yield from walk(child)

        forbidden = {'Product', 'ProductModel', 'IndividualProduct', 'ProductGroup',
                     'SomeProducts', 'Offer', 'AggregateOffer', 'Review', 'AggregateRating'}
        allowed = {'@type', '@id', 'name', 'alternateName', 'description', 'url',
                   'image', 'identifier', 'mainEntityOfPage'}
        for lang in C.LANGS:
            for product in C.P:
                with self.subTest(lang=lang, product=product['id']):
                    url, page = PG.page_product(lang, product)
                    graph = [node for block in structured_data(page)
                             for node in block['@graph']]
                    for node in walk(graph):
                        types = node.get('@type', [])
                        if isinstance(types, str):
                            types = [types]
                        normalized = {t.rsplit('/', 1)[-1] for t in types}
                        self.assertFalse(normalized & forbidden, node)
                    item_id = C.abs_url(url) + '#product'
                    items = [n for n in graph if n.get('@id') == item_id]
                    self.assertEqual(len(items), 1)
                    item = items[0]
                    self.assertEqual(item['@type'], 'Thing')
                    self.assertFalse(set(item) - allowed)
                    self.assertEqual(item['name'], C.pFullName(lang, product))
                    self.assertEqual(item['description'], C.pDesc(lang, product))
                    self.assertEqual(item['url'], C.abs_url(url))
                    self.assertEqual(item['image'], [R.img_abs(product['img'], 1000)])
                    pages = [n for n in graph if n.get('@type') == 'ItemPage']
                    self.assertEqual(len(pages), 1)
                    self.assertEqual(pages[0]['mainEntity'], {'@id': item_id})
                    self.assertEqual(item['mainEntityOfPage'], {'@id': pages[0]['@id']})
                    self.assertEqual(pages[0]['inLanguage'], C.EX[lang]['hreflang'])
                    self.assertEqual(pages[0]['primaryImageOfPage']['url'], item['image'][0])

    def test_localized_itemlist_names(self):
        for lang in C.LANGS:
            items = R.ld_itemlist(lang, C.P, 'Test')['itemListElement']
            self.assertEqual([i['name'] for i in items],
                             [C.pFullName(lang, p) for p in C.P])

    def test_script_data_cannot_close_script_element(self):
        payload = '</script><script>alert(1)</script>'
        self.assertEqual(R.jsonld({'name': payload}).count('</script>'), 1)
        with patch.object(C, 'pDesc', return_value=payload):
            item = R.ld_catalog_item('de', C.BY_ID['theta-60'])
            serialized = R.jsonld(item)
            self.assertEqual(serialized.count('</script>'), 1)
            self.assertNotIn(payload, serialized)
            self.assertIn('\\u003c', serialized)
            parsed = json.loads(serialized.split('>', 1)[1].rsplit('</script>', 1)[0])
            self.assertEqual(parsed['description'], payload)
        with patch.dict(C.COMPANY, email=payload):
            self.assertNotIn('</script>', R.boot_json('de'))

    def test_theta_cut_limits_keep_their_meaning_in_html_and_public_catalogue(self):
        # The manufacturer's current datasheet distinguishes strict limits for
        # separation/recommended cuts. A dropped or reversed '<' changes the
        # specification; check the rendered card, page and public catalogue.
        # Product-specific properties do not belong on neutral Thing markup.
        catalogue = {row['id']: row for row in B.products_json()['products']}
        labels = {
            'de': ('Trennschnitt', 'Empfohlener Schnitt'),
            'fr': ('Coupe de séparation', 'Coupe recommandée'),
            'it': ('Taglio di separazione', 'Taglio consigliato'),
        }
        for lang, names in labels.items():
            for pid in ('theta-60', 'theta-60-aut'):
                with self.subTest(lang=lang, product=pid):
                    product = C.BY_ID[pid]
                    page = PG.page_product(lang, product)[1]
                    card = R.pcard(lang, product)
                    for name, limit in zip(names, ('35', '25')):
                        self.assertIn(f'{name} &lt; {limit} mm', page)
                        self.assertIn(f'&lt; {limit} mm', card)
                    data = catalogue[pid]
                    rows = [row for table in data['techdata'][lang] for row in table['rows']]
                    for name, limit in zip(names, ('35', '25')):
                        values = [value for row in rows if row['label'] == name
                                  for value in row['values'].values()]
                        self.assertTrue(values)
                        self.assertTrue(all(v.replace(' ', '') == '<' + limit + 'mm' for v in values))
                        self.assertIn(f'{name} < {limit} mm', data['highlights'][lang])

    def test_lastmod_ignores_runtime_changes_but_keeps_indexable_content(self):
        base = '''<head><title>PlasmaFix 51</title>
<meta name="description" content="Gebrauchtes Mikroplasmageraet">
<meta http-equiv="Content-Security-Policy" content="script-src 'sha256-old'">
<link rel="canonical" href="https://www.ves-tech.ch/produkte/occasion/plasmafix-51/">
<link rel="alternate" hreflang="fr-CH" href="/fr/produits/occasion/plasmafix-51/">
<link rel="stylesheet" href="/assets/css/site.css?v=12345678">
<script>window.VT={"analytics":{"campaigns":{"old":{}}}};</script>
<script type="application/ld+json">{"name":"PlasmaFix 51","description":"Literal <meta http-equiv='Content-Security-Policy' content='keep'>"}</script>
<script src="/assets/js/app.js?v=12345678" integrity="sha256-old"></script>
</head><main><h1>PlasmaFix 51</h1><p>Gepruefte Occasion</p>
<a href="/kontakt/">Beratung</a><img src="/assets/img/device.webp"></main>'''
        runtime = base.replace('12345678', 'abcdef12').replace('sha256-old', 'sha256-new')
        runtime = runtime.replace('"campaigns":{"old":{}}', '"campaigns":{"new":{}}')
        self.assertEqual(B._inhalt_fuer_lastmod(base), B._inhalt_fuer_lastmod(runtime))
        # Each SEO/content change must remain visible to lastmod independently.
        changes = [
            ('<title>PlasmaFix 51', '<title>PlasmaFix 51 Occasion'),
            ('content="Gebrauchtes Mikroplasmageraet"', 'content="Geprueftes Mikroplasmageraet"'),
            ('https://www.ves-tech.ch/produkte/occasion/plasmafix-51/', 'https://www.ves-tech.ch/produkte/'),
            ('https://www.ves-tech.ch/produkte/occasion/plasmafix-51/', 'https://www.ves-tech.ch/produkte/occasion/plasmafix-51/?v=12345678'),
            ('hreflang="fr-CH"', 'hreflang="it-CH"'),
            ('"name":"PlasmaFix 51"', '"name":"PlasmaFix 51 Occasion"'),
            ("content='keep'", "content='changed'"),
            ('Gepruefte Occasion', 'Drei gepruefte Occasionen'),
            ('href="/kontakt/"', 'href="/service/"'),
            ('/assets/img/device.webp', '/assets/img/other.webp'),
            ('/assets/js/app.js', '/assets/js/replacement.js'),
            ('window.VT={"analytics":{"campaigns":{"old":{}}}};', 'window.VT={};customLogic();'),
        ]
        for before, after in changes:
            with self.subTest(change=before):
                self.assertIn(before, base)
                self.assertNotEqual(B._inhalt_fuer_lastmod(base), B._inhalt_fuer_lastmod(base.replace(before, after)))

    def test_lastmod_keeps_existing_date_for_runtime_only_update(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(B, 'OUT', pathlib.Path(tmp)), \
                patch.object(B, 'LASTMOD_DATEI', pathlib.Path(tmp) / 'lastmod.json'), \
                patch.object(B, '_datum_aus_git', return_value='2026-09-19'):
            page = pathlib.Path(tmp) / 'index.html'
            page.write_text('<h1>Product</h1><script>window.VT={"campaigns":1};</script>')
            with patch.object(B, 'TODAY', '2026-09-20'):
                dates, _, _ = B.lastmod_pflegen(['/'])
            self.assertEqual(dates['/'], '2026-09-19')
            page.write_text('<h1>Product</h1><script>window.VT={"campaigns":2};</script>')
            with patch.object(B, 'TODAY', '2026-09-21'):
                dates, changed, first = B.lastmod_pflegen(['/'])
                self.assertEqual((dates['/'], changed, first), ('2026-09-19', 0, False))
                page.write_text('<h1>Updated product</h1><script>window.VT={"campaigns":2};</script>')
                dates, changed, _ = B.lastmod_pflegen(['/'])
                self.assertEqual((dates['/'], changed), ('2026-09-21', 1))

    def test_analytics_and_privacy_follow_configuration(self):
        for lang in C.LANGS:
            for token in ('', '0' * 32):
                for ahrefs in ('', 'a' * 22):
                    with patch.object(C, 'cloudflare_analytics_token', return_value=token), \
                            patch.object(C, 'ahrefs_analytics_key', return_value=ahrefs), \
                            patch.object(C, 'ga4_measurement_id', return_value=''):
                        enabled = bool(token or ahrefs)
                        self.assertEqual(C.analytics_enabled(), enabled)
                        panel, policy = R.analytics_html(lang), R.csp(lang)
                        self.assertEqual(bool(panel), enabled)
                        hosts = {urlsplit(value).hostname for value in policy.replace(';', ' ').split() if urlsplit(value).scheme == 'https'}
                        expected = set()
                        if token:
                            expected.add('static.cloudflareinsights.com')
                        if ahrefs:
                            expected.add('analytics.ahrefs.com')
                        self.assertEqual(hosts & {'static.cloudflareinsights.com', 'analytics.ahrefs.com'}, expected)
                        self.assertNotIn("'unsafe-inline'", policy)
                        if enabled:
                            self.assertIn('data-ahrefs-key="' + ahrefs + '"', panel)
                            provider = 'both' if token and ahrefs else 'cloudflare' if token else 'ahrefs'
                            self.assertIn(R.e(C.t(lang, 'analytics_text_' + provider)), panel)
                            self.assertIn("'" + R.script_integrity('assets/js/analytics.js') + "'", policy)
                        html = PG.page_legal(lang, 'privacy')[1]
                        self.assertNotIn('{runtime_', html)
                        self.assertIn(R.e(C.t(lang, 'privacy_analytics_common' if enabled else 'privacy_analytics_off')), html)
                        for provider, active in [('cloudflare', token), ('ahrefs', ahrefs)]:
                            self.assertEqual(R.e(C.t(lang, 'privacy_analytics_' + provider)) in html, bool(active))
            for key in ('', 'test'):
                with patch.object(C, 'web3forms_key', return_value=key):
                    self.assertIn(C.t(lang, 'privacy_delivery_direct' if key else 'privacy_delivery_mail'),
                                  PG.page_legal(lang, 'privacy')[1])

    def test_configuration_precedence_and_invalid_token(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(C, 'BUILD', pathlib.Path(tmp)):
            (C.BUILD / 'config.local.json').write_text('{"cloudflare_analytics_token":""}')
            (C.BUILD / 'config.public.json').write_text(json.dumps({'cloudflare_analytics_token': 'a' * 32}))
            with patch.dict('os.environ', {'CLOUDFLARE_ANALYTICS_TOKEN': ''}):
                self.assertEqual(C.cloudflare_analytics_token(), '')
            with patch.dict('os.environ', {'CLOUDFLARE_ANALYTICS_TOKEN': 'b' * 32}):
                self.assertEqual(C.cloudflare_analytics_token(), 'b' * 32)
            with patch.dict('os.environ', {'CLOUDFLARE_ANALYTICS_TOKEN': 'not-a-beacon-token'}):
                with self.assertRaises(ValueError):
                    C.cloudflare_analytics_token()

    def test_ahrefs_configuration_rejects_credentials_and_preserves_precedence(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(C, 'BUILD', pathlib.Path(tmp)):
            public = C.BUILD / 'config.public.json'
            local = C.BUILD / 'config.local.json'
            public.write_text(json.dumps({'ahrefs_analytics_key': 'a' * 22}))
            with patch.dict('os.environ', {'AHREFS_ANALYTICS_KEY': ''}):
                self.assertEqual(C.ahrefs_analytics_key(), 'a' * 22)
                local.write_text(json.dumps({'ahrefs_analytics_key': ''}))
                self.assertEqual(C.ahrefs_analytics_key(), '')
            with patch.dict('os.environ', {'AHREFS_ANALYTICS_KEY': 'b' * 22}):
                self.assertEqual(C.ahrefs_analytics_key(), 'b' * 22)
            for invalid in ('api-credential-must-not-be-used-here', '<script>', 'a' * 21, 'a' * 23):
                with patch.dict('os.environ', {'AHREFS_ANALYTICS_KEY': invalid}), self.assertRaises(ValueError):
                    C.ahrefs_analytics_key()
        with patch.object(C, 'cloudflare_analytics_token', return_value='a' * 32), \
                patch.object(C, 'ahrefs_analytics_key', side_effect=ValueError('invalid')):
            with self.assertRaises(ValueError):
                C.analytics_enabled()

    def test_analytics_boot_contains_only_known_public_dimensions(self):
        for lang in C.LANGS:
            cfg = json.loads(R.boot_json(lang).removeprefix('window.VT=').removesuffix(';'))['analytics']
            self.assertEqual(cfg['products'], {p['id']: p['cat'] for p in C.P})
            self.assertEqual(cfg['campaigns'], C.analytics_campaigns())
            self.assertEqual(cfg['contactPath'], C.u_page(lang, 'contact'))
            self.assertEqual(cfg['servicePaths'][C.u_service(lang)], 'overview')
            for key in C.SERVICE_KEYS:
                self.assertEqual(cfg['servicePaths'][C.u_service(lang, key)], key)
            self.assertNotIn('/404.html', cfg['paths'])
            self.assertNotIn('/unknown/customer-name/', cfg['paths'])
            self.assertEqual(len(cfg['paths']), len(set(cfg['paths'])))
            for route_lang in C.LANGS:
                # Reviewed campaign tuples must work throughout the catalogue,
                # including the priority occasion and every service route.
                for product in C.P:
                    self.assertIn(C.u_prod(route_lang, product), cfg['paths'])
                self.assertIn(C.u_prod(route_lang, C.BY_ID['plasmafix-51']), cfg['paths'])
                for key in (None,) + C.SERVICE_KEYS:
                    self.assertIn(C.u_service(route_lang, key), cfg['paths'])
            for path in cfg['paths']:
                self.assertTrue((C.ROOT / path.lstrip('/') / 'index.html').exists(), path)

    def test_campaign_registry_rejects_free_text_and_mixed_sources(self):
        valid = {'source': 'linkedin', 'medium': 'organic_social',
                 'campaign': 'service-2026', 'content': 'profil-de'}
        for change in ({'content': 'person@example.com'}, {'source': 'unreviewed'},
                       {'medium': 'local_listing'}, {'message': 'customer text'}):
            with patch.object(C, 'ANALYTICS_CAMPAIGNS', {'test': {**valid, **change}}):
                with self.assertRaises(ValueError):
                    C.analytics_campaigns()
        with patch.object(C, 'ANALYTICS_CAMPAIGNS', {'a': valid, 'b': valid}):
            with self.assertRaises(ValueError):
                C.analytics_campaigns()

    def test_personal_forms_have_clean_localized_post_destinations(self):
        for lang in C.LANGS:
            expected = 'action="' + C.u_page(lang, 'contact') + '" method="post"'
            self.assertIn(expected, R.cart_drawer(lang))
            self.assertIn(expected, PG.page_contact(lang)[1])

    def test_guides_and_catalog_are_complete(self):
        self.assertEqual(set(C.BUYING_GUIDE), set(C.CAT_BY_ID))
        for cid, translations in C.BUYING_GUIDE.items():
            self.assertEqual(set(translations), set(C.LANGS))
            for lang, guide in translations.items():
                self.assertIn(R.e(guide['intro']), PG.page_cat(lang, C.CAT_BY_ID[cid])[1])
                self.assertTrue(all(title and text for title, text in guide['criteria']))
        data = B.products_json()
        self.assertEqual(data['count'], len(C.P))
        self.assertNotIn('@context', data)  # custom JSON is not schema.org JSON-LD
        for product in data['products']:
            self.assertEqual(set(product['names']), set(C.LANGS))

    def test_all_standalone_subcategories_have_specific_visible_guides(self):
        product_urls = {C.u_prod(lang, product) for lang in C.LANGS for product in C.P}
        expected = {(cat['id'], sub) for cat in C.CATS for sub in cat['subs']
                    if all(C.u_sub(lang, cat['id'], sub) not in product_urls
                           for lang in C.LANGS)}
        actual = {(cid, sub) for cid, subs in C.SUBCATEGORY_GUIDES.items() for sub in subs}
        self.assertEqual(actual, expected)
        self.assertEqual(len(expected), 23)
        self.assertNotIn(('schweissgeraete', 'Plasma TIG'), actual)
        intros = {lang: set() for lang in C.LANGS}
        rendered = 0
        for cid, sub in sorted(expected):
            translations = C.SUBCATEGORY_GUIDES[cid][sub]
            self.assertEqual(set(translations), set(C.LANGS))
            for lang, guide in translations.items():
                with self.subTest(category=cid, subcategory=sub, lang=lang):
                    self.assertTrue(guide['intro'].strip())
                    self.assertNotEqual(guide['intro'], C.catD(lang, C.CAT_BY_ID[cid]))
                    self.assertNotIn(guide['intro'], intros[lang])
                    intros[lang].add(guide['intro'])
                    sizes = {('schweissgeraete', 'WIG / TIG'): (5,),
                             ('plasmaschneiden', 'Schneidtische'): (4,)}
                    self.assertIn(len(guide['criteria']), sizes.get((cid, sub), (2, 3)))
                    url, page = PG.page_cat(lang, C.CAT_BY_ID[cid], sub)
                    self.assertEqual(url, C.u_sub(lang, cid, sub))
                    main = page.split('<main id="main">', 1)[1].split('</main>', 1)[0]
                    self.assertIn(R.e(guide['intro']), main)
                    self.assertIn('class="buying-guide"', main)
                    for title, text in guide['criteria']:
                        self.assertTrue(title.strip() and text.strip())
                        self.assertIn(f'<dt>{R.e(title)}</dt><dd>{R.e(text)}</dd>', main)
                    self.assertIn(PG.category_contact_url(lang, cid, sub), MainLinks(page).links)
                    rendered += 1
        self.assertEqual(rendered, 23 * len(C.LANGS))
        self.assertEqual(len(set().union(*intros.values())), 23 * len(C.LANGS))

    def test_subcategory_copy_is_text_not_executable_markup(self):
        payload = '<img src=x onerror="alert(1)"> & "quoted"'
        for lang in C.LANGS:
            with patch.dict(C.SUBCATEGORY_GUIDES['occasion']['Mikroplasma'][lang],
                            intro=payload, criteria=[[payload, payload], ['Second', 'Criterion']]):
                page = PG.page_cat(lang, C.CAT_BY_ID['occasion'], 'Mikroplasma')[1]
                self.assertNotIn(payload, page)
                self.assertGreaterEqual(page.count(R.e(payload)), 3)

    def test_service_and_microplasma_links_are_in_main_content(self):
        for lang in C.LANGS:
            with self.subTest(lang=lang):
                home = MainLinks(PG.page_home(lang)[1]).links
                self.assertIn(C.u_service(lang), home)
                self.assertIn(C.u_service(lang, 'repair'), home)
                self.assertIn(C.u_service(lang, 'calib'), home)
                about = MainLinks(PG.page_about(lang)[1]).links
                for key in ('repair', 'calib', 'auto'):
                    self.assertIn(C.u_service(lang, key), about)
                processes = MainLinks(PG.page_processes(lang)[1]).links
                self.assertIn(C.u_service(lang, 'auto'), processes)
                self.assertIn(C.u_service(lang, 'calib'), processes)
                self.assertIn(C.u_sub(lang, 'occasion', 'Mikroplasma'), processes)

    def test_accessory_family_links_remain_visible_and_qualified(self):
        for lang in C.LANGS:
            for pid, target in [('wk300', 'mms'), ('dvl420', 'hypermig-x')]:
                with self.subTest(lang=lang, product=pid):
                    product = C.BY_ID[pid]
                    url, page = PG.page_product(lang, product)
                    self.assertEqual(url, C.u_prod(lang, product))
                    self.assertIn(C.u_prod(lang, C.BY_ID[target]), MainLinks(page).links)
                    context = PG.accessory_context_html(lang, product)
                    if pid == 'wk300':
                        self.assertIn('MMS-3000' if lang == 'de' else 'MMS 3000', context)
                    # A contextual link must not broaden ACC's compatibility list.
                    self.assertNotIn(pid, C.relatedAcc(C.BY_ID[target]))
                    payload = '<img src=x onerror="alert(1)"> & {device}'
                    with patch.dict(C.EX[lang], {f'accessory_context_{pid}': payload}):
                        escaped = PG.accessory_context_html(lang, product)
                        self.assertNotIn('<img', escaped)
                        self.assertIn('&lt;img', escaped)
                        self.assertIn('href="' + C.u_prod(lang, C.BY_ID[target]) + '"', escaped)
            self.assertEqual(PG.accessory_context_html(lang, C.BY_ID['mf240w']), '')

    def test_context_links_escape_copy_and_preserve_localized_terms(self):
        payload = '<img src=x onerror="alert(1)"> & '
        for lang in C.LANGS:
            original = C.t(lang, 'usp_1_p')
            terms = C.t(lang, 'usp_service_terms')
            with patch.dict(C.EX[lang], usp_1_p=payload + original):
                row = R.usp_row(lang, service_links=True)
                self.assertNotIn(payload, row)
                self.assertIn(R.e(payload), row)
                for key in ('repair', 'calib'):
                    self.assertIn(f'href="{C.u_service(lang, key)}">{R.e(terms[key])}</a>', row)
            with patch.dict(C.EX[lang], process_followup_service=payload + '{automation} {calibration}'):
                followup = PG.process_followup(lang)
                self.assertNotIn(payload, followup)
                self.assertIn(R.e(payload), followup)
                self.assertIn('href="' + C.u_service(lang, 'auto') + '"', followup)
                self.assertIn('href="' + C.u_service(lang, 'calib') + '"', followup)

    def test_deployment_excludes_sources_and_private_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / 'site'
            package(target)
            for private in ['build', '.git', '.claude', 'docs', 'reports', 'data/P.json', 'README.md']:
                self.assertFalse((target / private).exists(), private)
            for public in ['index.html', 'sitemap.xml', 'sitemap-index.xml', 'sitemaps/de.xml',
                           'sitemaps/fr.xml', 'sitemaps/it.xml', 'sitemaps/en.xml', 'sitemaps/es.xml', 'assets/js/analytics.js',
                           'data/products.json', 'data/search-fr.json', '.well-known/security.txt']:
                self.assertTrue((target / public).exists(), public)
            with self.assertRaises(ValueError):
                package(target)

    def test_indexnow_includes_removed_urls_and_ignores_date_only_changes(self):
        previous = {
            '/same/': {'h': 'same', 'd': '2026-09-19'},
            '/updated/': {'h': 'old', 'd': '2026-09-19'},
            '/removed/': {'h': 'removed', 'd': '2026-09-19'},
        }
        current = {
            '/same/': {'h': 'same', 'd': '2026-09-20'},
            '/updated/': {'h': 'new', 'd': '2026-09-20'},
            '/added/': {'h': 'added', 'd': '2026-09-20'},
        }
        self.assertEqual(changed_paths(previous, current),
                         ['/added/', '/removed/', '/updated/'])


if __name__ == '__main__':
    unittest.main()
