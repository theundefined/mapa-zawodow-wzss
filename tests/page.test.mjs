// Czyste funkcje ze strony i service worker, bez przeglądarki.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const read = path => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const html = read('map.html');

const helpers = html.split('// <helpers>')[1].split('// </helpers>')[0];
const h = vm.runInNewContext(`${helpers.slice(helpers.indexOf('\n'))}
    ({ parseDateRange, upcomingCompetitions, overlaps, dateRangeFor, formatLocalDate, escapeHtml, safeUrl })`, { Date });

const iso = range => [h.formatLocalDate(range.start), h.formatLocalDate(range.end)];

test('map.html i docs/index.html są identyczne', () => {
    assert.equal(read('docs/index.html'), html);
});

test('zakresy dat, także przez koniec miesiąca i roku', () => {
    assert.deepEqual(iso(h.parseDateRange('10 sty 2026')), ['2026-01-10', '2026-01-10']);
    assert.deepEqual(iso(h.parseDateRange('27 - 28 lut 2026')), ['2026-02-27', '2026-02-28']);
    assert.deepEqual(iso(h.parseDateRange('27 lut - 1 mar 2026')), ['2026-02-27', '2026-03-01']);
    assert.deepEqual(iso(h.parseDateRange('31 gru - 2 sty 2027')), ['2026-12-31', '2027-01-02']);
    assert.equal(h.parseDateRange('wkrótce'), null);
});

test('trwające zawody nadal są nadchodzące i łapią się w filtr', () => {
    const list = [{ date: '28 - 30 gru 2026' }, { date: '1 gru 2026' }];
    assert.equal(h.upcomingCompetitions(list, new Date(2026, 11, 29)).length, 1);
    assert.ok(h.overlaps('28 - 30 gru 2026', new Date(2026, 11, 29), new Date(2026, 11, 31)));
    assert.ok(!h.overlaps('28 - 30 gru 2026', new Date(2026, 11, 31), null));
});

test('skróty zakresów dat liczone w czasie lokalnym', () => {
    assert.equal(process.env.TZ, 'Europe/Warsaw', 'uruchom z TZ=Europe/Warsaw');
    const today = new Date(2026, 11, 27, 12);
    assert.deepEqual([...h.dateRangeFor('currentMonth', today)], ['2026-12-01', '2026-12-31']);
    assert.deepEqual([...h.dateRangeFor('nextMonth', today)], ['2027-01-01', '2027-01-31']);
    assert.deepEqual([...h.dateRangeFor('next7days', today)], ['2026-12-27', '2027-01-03']);
});

test('dane ze scrapera są escapowane', () => {
    assert.equal(h.escapeHtml('<img src=x onerror="a">&'), '&lt;img src=x onerror=&quot;a&quot;&gt;&amp;');
    assert.equal(h.safeUrl('javascript:alert(1)'), '');
    assert.equal(h.safeUrl('https://example.org/a'), 'https://example.org/a');
});

test('service worker usuwa tylko własne stare cache', async () => {
    const deleted = [];
    const handlers = {};
    vm.runInNewContext(read('docs/sw.js'), {
        self: { addEventListener: (name, fn) => { handlers[name] = fn; }, clients: { claim() {} } },
        caches: {
            keys: async () => ['wzss-mapa-v0', 'wzss-mapa-v1', 'inna-aplikacja-v3'],
            delete: async key => deleted.push(key),
        },
    });
    let done;
    handlers.activate({ waitUntil: promise => { done = promise; } });
    await done;
    assert.deepEqual(deleted, ['wzss-mapa-v0']);
});
