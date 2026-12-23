import { beforeEach, describe, expect, it, vi } from 'vitest';

type Row = { id: string; matchKey: string; eventKey: string; teamNumber: number; processedAt?: string; heatmapDataUrl?: string };
const rows = new Map<string, Row>();

vi.mock('@/core/db/database', () => ({
  db: {
    cvMatchTelemetry: {
      where: () => ({
        equals: (event: string) => ({
          toArray: async () => [...rows.values()].filter((r) => r.eventKey === event),
        }),
      }),
      update: async (id: string, patch: Partial<Row>) => {
        rows.set(id, { ...rows.get(id)!, ...patch });
      },
    },
  },
  importCvMatchTelemetryEntries: async (entries: Row[]) => {
    for (const e of entries) {
      rows.set(e.id, { ...e, heatmapDataUrl: rows.get(e.id)?.heatmapDataUrl });
    }
  },
}));

const EVENT = '2026test';
const BASE = 'https://site.test/cv-api';
const processed: Record<string, string> = {};
let calls: string[] = [];
let failHeatmaps = false;

const bundle = (match: string) => ({
  schema_version: 1,
  match_key: match,
  event_key: EVENT,
  processed_at: processed[match],
  red_teams: ['1', '2'],
  blue_teams: [],
  teams_telemetry: { '1': { alliance: 'red' }, '2': { alliance: 'red' } },
});

function count(action: string) {
  return calls.filter((c) => c === action).length;
}

beforeEach(() => {
  vi.resetModules();
  rows.clear();
  calls = [];
  failHeatmaps = false;
  for (const k of Object.keys(processed)) delete processed[k];
  processed[`${EVENT}_qm1`] = 'a';
  processed[`${EVENT}_qm2`] = 'a';
  const store = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
  vi.stubGlobal('window', { location: { origin: 'https://site.test' }, dispatchEvent: vi.fn() });
  vi.stubGlobal(
    'FileReader',
    class {
      result = '';
      onload: (() => void) | null = null;
      readAsDataURL() {
        this.result = 'data:image/png;base64,AA';
        queueMicrotask(() => this.onload?.());
      }
    }
  );
  vi.stubGlobal('fetch', async (input: string) => {
    const q = new URL(input).searchParams;
    const action = q.get('action')!;
    calls.push(action);
    if (action === 'health') return Response.json({ ok: true });
    if (action === 'index') {
      return Response.json({
        event_key: EVENT,
        matches: Object.entries(processed).map(([match_key, processed_at]) => ({ match_key, processed_at })),
      });
    }
    if (action === 'bundle') return Response.json(bundle(q.get('match')!));
    if (failHeatmaps) return new Response(null, { status: 500 });
    // The server has no heatmap for team 2
    if (q.get('team') === '2') return new Response(null, { status: 204 });
    return new Response(new Uint8Array(200), { headers: { 'Content-Type': 'image/png' } });
  });
});

describe('pullCvBundlesForEvent', () => {
  it('downloads everything once, then only the index', async () => {
    const { pullCvBundlesForEvent } = await import('./cvSyncClient');
    const first = await pullCvBundlesForEvent(BASE, EVENT);
    expect(first).toMatchObject({ importedMatches: 2, importedTeams: 4 });
    expect([count('bundle'), count('heatmap')]).toEqual([2, 4]);

    calls = [];
    const again = await pullCvBundlesForEvent(BASE, EVENT);
    expect(again.importedMatches).toBe(0);
    expect([count('index'), count('bundle'), count('heatmap')]).toEqual([1, 0, 0]);
    expect(window.dispatchEvent).toHaveBeenCalledTimes(1);
  });

  it('downloads a new match and a match processed again', async () => {
    const { pullCvBundlesForEvent } = await import('./cvSyncClient');
    await pullCvBundlesForEvent(BASE, EVENT);
    processed[`${EVENT}_qm2`] = 'b';
    processed[`${EVENT}_qm3`] = 'a';
    const next = await pullCvBundlesForEvent(BASE, EVENT);
    expect(next.matchKeys).toEqual([`${EVENT}_qm2`, `${EVENT}_qm3`]);
    expect((await pullCvBundlesForEvent(BASE, EVENT)).importedMatches).toBe(0);
  });

  it('fetches heatmaps that failed the first time', async () => {
    const { pullCvBundlesForEvent } = await import('./cvSyncClient');
    failHeatmaps = true;
    await pullCvBundlesForEvent(BASE, EVENT);
    failHeatmaps = false;
    calls = [];
    await pullCvBundlesForEvent(BASE, EVENT);
    expect([count('bundle'), count('heatmap')]).toEqual([0, 4]);
    expect(rows.get(`${EVENT}_qm1_1`)?.heatmapDataUrl).toBeTruthy();
  });

  it('force downloads everything, and two pulls at once share one', async () => {
    const { pullCvBundlesForEvent } = await import('./cvSyncClient');
    await Promise.all([pullCvBundlesForEvent(BASE, EVENT), pullCvBundlesForEvent(BASE, EVENT)]);
    expect(count('bundle')).toBe(2);
    expect((await pullCvBundlesForEvent(BASE, EVENT, { force: true })).importedMatches).toBe(2);
  });
});
