import { CardTable } from '../shared/card-table';
import { WatchlistPicker } from '../shared/watchlist-picker';
import { SymbolSearch } from '../shared/symbol-search';
import { Component, inject, signal, computed, OnInit, OnDestroy } from '@angular/core';
import { CurrencyPipe, DecimalPipe, KeyValuePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Api, message, query } from '../core/api';
import { Feedback } from '../core/feedback';
import { Stock } from '../core/models';
import { Heading, ErrorBox } from '../shared/ui';
import { Icon } from '../shared/icon';
@Component({
  selector: 'ax-markets',
  imports: [
    CardTable,
    WatchlistPicker,
    SymbolSearch,
    Heading,
    ErrorBox,
    Icon,
    FormsModule,
    CurrencyPipe,
    DecimalPipe,
    KeyValuePipe,
    RouterLink,
  ],
  template: `<ax-heading
      title="Find your next opportunity."
      subtitle="Explore the market. Keep the right names in sight."
      eyebrow="MARKET EXPLORER"
      ><button class="btn" [disabled]="loading()" (click)="load()">
        <ax-icon name="refresh" />Refresh</button
      ><button class="btn primary" (click)="openMomentum()">
        <ax-icon name="bolt" />{{ scanBusy() ? 'Scanning…' : 'Momentum scan' }}
      </button></ax-heading
    ><ax-error [text]="error()" />
    @if (momentumMode()) {
      <div class="panel momentum">
        <div class="panel-heading">
          <div>
            <h2>Momentum scanner</h2>
            <p class="muted">
              Hard screen: market cap ₹1,000 Cr – ₹1 lakh Cr · within 5% of the 52-week high · above
              the 200-day average. Survivors are scored on the full checklist.
            </p>
          </div>
          <div class="button-row">
            <button class="btn small" (click)="momentumMode.set(false)">← All instruments</button>
            <button
              class="btn small"
              [class.primary]="bestOnly()"
              [attr.aria-pressed]="bestOnly()"
              (click)="bestOnly.set(!bestOnly())"
            >
              Best only (80+)
            </button>
            <button class="btn small" [disabled]="scanBusy()" (click)="scan(true)">Re-scan</button>
          </div>
        </div>
        @if (scanBusy()) {
          <div class="mom-progress" role="progressbar" [attr.aria-valuenow]="scanPct()">
            <div [style.width.%]="scanPct()"></div>
          </div>
        }
        @if (scanStatus()) {
          <p class="muted">{{ scanStatus() }}</p>
        }
        @if (momentum().length) {
          <p class="muted">
            Showing {{ momentumShown().length }} of {{ momentum().length }} qualifying stocks, best
            first.
          </p>
        }
        @for (m of momentumShown(); track m.symbol; let i = $index) {
          <article class="mom-card">
            <div class="mom-head">
              <button
                class="icon-btn star"
                [class.starred]="isWatched(m.symbol)"
                [attr.aria-label]="(isWatched(m.symbol) ? 'Remove ' : 'Watch ') + m.symbol"
                [disabled]="pending() === m.symbol"
                (click)="toggle(m)"
              >
                <ax-icon name="star" />
              </button>
              <button
                class="mom-row"
                [attr.aria-expanded]="expanded() === m.symbol"
                (click)="expanded.set(expanded() === m.symbol ? '' : m.symbol)"
              >
                <span class="mom-rank">{{ i + 1 }}</span>
                <span class="mom-grade" [attr.data-grade]="m.grade">{{ m.grade }}</span>
                <span class="mom-name"
                  ><strong>{{ m.symbol }}</strong
                  ><small>{{ m.name }} · {{ m.sector || 'Other' }}</small></span
                >
                <span class="mom-num"
                  ><small>Price</small>{{ m.ltp | currency: 'INR' }}</span
                >
                <span class="mom-num"><small>Market cap</small>{{ mcap(m.market_cap_cr) }}</span>
                <span class="mom-score"
                  ><b>{{ m.score }}</b
                  ><small>{{ m.passed }}/{{ m.total_checks }} checks</small></span
                >
                <span class="mom-verdict">{{ m.verdict }}</span>
              </button>
            </div>
            @if (expanded() === m.symbol) {
              <div class="mom-checks">
                @for (c of m.checks; track c.label) {
                  <span
                    class="mom-chip"
                    [class.ok]="c.pass === true"
                    [class.bad]="c.pass === false"
                    [attr.title]="'Target: ' + c.target"
                  >
                    <b>{{ c.pass === true ? '✓' : c.pass === false ? '✕' : '–' }}</b>
                    {{ c.label }} <em>{{ c.value }}</em>
                  </span>
                }
              </div>
              <div class="button-row mom-actions">
                <a class="btn small" routerLink="/charts" [queryParams]="{ symbol: m.symbol, view: 'single' }">Open chart</a>
                <a class="btn small" routerLink="/orders" [queryParams]="{ symbol: m.symbol }">Buy / sell</a>
              </div>
            }
          </article>
        } @empty {
          @if (!scanBusy()) {
            <p class="empty-cell">
              {{
                momentum().length
                  ? 'No stock scores 80 or more today. Turn off “Best only” to see the rest.'
                  : 'No stocks passed the hard screen today.'
              }}
            </p>
          }
        }
        <p class="muted mom-note">
          Not checked automatically — judge these yourself: bull-flag pattern, number of bases (≤3),
          earnings growth, the business story and sector strength.
        </p>
      </div>
    } @else {
    <div class="panel">
      <div class="toolbar">
        <div class="search-input">
          <ax-icon name="search" /><ax-symbol-search
            label="Search stocks and indices"
            [value]="search()"
            (valueChange)="search.set($event); reset()"
            [equity]="false"
            [required]="false"
          />
        </div>
        <select
          aria-label="Sector"
          [ngModel]="sector()"
          (ngModelChange)="sector.set($event); reset()"
        >
          <option value="">All sectors</option>
          @for (s of sectors(); track s) {
            <option>{{ s }}</option>
          }
        </select>
        <div class="segmented">
          <button [class.active]="!watchOnly()" (click)="watchOnly.set(false); reset()">
            All instruments</button
          ><button [class.active]="watchOnly()" (click)="watchOnly.set(true); reset()">
            Watchlist <span class="count">{{ watch().length }}</span>
          </button>
        </div>
      </div>
      <div class="toolbar secondary">
        <span
          >{{ filtered().length | number }} instruments
          <span class="muted"
            >· {{ live() ? 'Broker quotes' : 'Quotes unavailable · connect Kite' }}</span
          ></span
        >
        <ax-watchlist-picker
          [names]="watchlistNames()"
          [selected]="listName"
          (changed)="selectWatchlist($event)"
          (created)="selectWatchlist($event)"
        />
        <select
          aria-label="Sort stocks"
          [ngModel]="sort()"
          (ngModelChange)="sort.set($event); reset()"
        >
          <option value="symbol">{{ search().trim() ? 'Best match · A–Z' : 'Symbol A–Z' }}</option>
          <option value="change">{{ search().trim() ? 'Best match · Change' : 'Change: high to low' }}</option>
        </select>
      </div>
      <div class="table-scroll">
        <table axCards>
          <thead>
            <tr>
              <th></th>
              <th>Instrument</th>
              <th>Sector</th>
              <th class="numeric">Last price</th>
              <th class="numeric">Change</th>
              <th class="numeric">Volume</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (s of visible(); track s.symbol) {
              <tr>
                <td>
                  <button
                    class="icon-btn star"
                    [class.starred]="isWatched(s.symbol)"
                    [attr.aria-label]="(isWatched(s.symbol) ? 'Remove ' : 'Watch ') + s.symbol"
                    [disabled]="pending() === s.symbol"
                    (click)="toggle(s)"
                  >
                    <ax-icon name="star" />
                  </button>
                </td>
                <td>
                  <div class="stock-name">
                    <span class="stock-monogram">{{ s.symbol.slice(0, 2) }}</span
                    ><span
                      ><strong>{{ s.symbol }}</strong
                      ><small>{{ s.name || s.company_name }}</small></span
                    >
                  </div>
                </td>
                <td>
                  <span class="pill subtle">{{ s.sector || 'Other' }}</span>
                </td>
                <td class="numeric">{{ s.ltp == null ? '—' : (s.ltp | currency: 'INR') }}</td>
                <td
                  class="numeric"
                  [class.positive]="(s.change_pct || 0) > 0"
                  [class.negative]="(s.change_pct || 0) < 0"
                >
                  {{ s.change_pct == null ? '—' : (s.change_pct | number: '1.2-2') + '%' }}
                </td>
                <td class="numeric">{{ s.volume == null ? '—' : (s.volume | number) }}</td>
                <td><div class="button-row"><a class="btn small" routerLink="/charts" [queryParams]="{ symbol: s.symbol, view: 'single' }">Open chart</a><button class="btn small" (click)="details(s)">Technicals</button></div></td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty-cell">
                  {{
                    loading()
                      ? 'Loading instruments…'
                      : 'No matching instruments. Try a different search or add to your watchlist.'
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <div class="pagination">
        <span>Page {{ page() }} of {{ pages() }}</span>
        <div class="button-row">
          <button class="btn small" [disabled]="page() === 1" (click)="move(-1)">← Previous</button
          ><button class="btn small" [disabled]="page() >= pages()" (click)="move(1)">
            Next →
          </button>
        </div>
      </div>
    </div>
    }
    @if (selected()) {
      <div class="modal-backdrop" (click)="selected.set(null)">
        <section
          class="modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="technical-title"
          (click)="$event.stopPropagation()"
        >
          <div class="panel-heading">
            <h2 id="technical-title">{{ selected()?.symbol }} · Technicals</h2>
            <button class="icon-btn" aria-label="Close technicals" (click)="selected.set(null)">
              <ax-icon name="close" />
            </button>
          </div>
          @if (technicalError()) {
            <ax-error [text]="technicalError()" />
          } @else if (!technical()) {
            <p>Loading technical indicators…</p>
          } @else {
            <div class="details-grid">
              @for (row of technical() | keyvalue; track row.key) {
                @if (isMetric(row.value)) {
                  <div class="detail-row">
                    <span>{{ row.key }}</span
                    ><strong>{{ row.value | number: '1.0-2' }}</strong>
                  </div>
                }
              }
            </div>
          }
          <a
            class="btn primary full"
            routerLink="/charts"
            [queryParams]="{ symbol: selected()?.symbol, view: 'single' }"
            (click)="selected.set(null)"
            >Open chart<ax-icon name="arrow"
          /></a>
          @if (selected()?.sector !== 'Indices') {
            <a
              class="btn full"
              routerLink="/orders"
              [queryParams]="{ symbol: selected()?.symbol }"
              (click)="selected.set(null)"
              >Buy / sell equity</a
            >
          }
        </section>
      </div>
    }`,
  styles: [
    `
      .mom-progress { height: 6px; border-radius: 3px; background: var(--line); overflow: hidden; margin: 10px 0 4px; }
      .mom-progress > div { height: 100%; background: var(--accent); transition: width 0.4s; }
      .mom-card { border: 1px solid var(--line); border-radius: 8px; margin: 8px 0; background: var(--surface); }
      .mom-head { display: flex; align-items: center; gap: 4px; padding: 4px 8px 4px 4px; }
      .mom-row { flex: 1; display: grid; grid-template-columns: 28px 34px minmax(140px, 1.6fr) 1fr 1fr 90px 1.1fr; align-items: center; gap: 12px; background: none; border: 0; padding: 8px; text-align: left; cursor: pointer; color: inherit; font: inherit; }
      .mom-row small { display: block; color: var(--muted); font-size: 11px; }
      .mom-rank { color: var(--muted); font-size: 12px; text-align: center; }
      .mom-grade { display: inline-flex; justify-content: center; align-items: center; width: 30px; height: 30px; border-radius: 6px; font-weight: 700; background: var(--surface-soft, #eef2f5); }
      .mom-grade[data-grade='A'] { background: var(--mint); color: var(--accent); }
      .mom-grade[data-grade='D'] { color: var(--red); }
      .mom-score b { font-size: 20px; }
      .mom-verdict { color: var(--muted); font-size: 12px; }
      .mom-checks { display: flex; flex-wrap: wrap; gap: 6px; padding: 4px 14px 10px; border-top: 1px solid var(--line); padding-top: 10px; }
      .mom-chip { font-size: 12px; padding: 3px 9px; border-radius: 12px; background: var(--surface-soft, #eef2f5); color: var(--muted); }
      .mom-chip.ok { background: var(--mint); color: var(--accent); }
      .mom-chip.bad { background: var(--surface-negative, #fbe9eb); color: var(--red); }
      .mom-chip em { font-style: normal; opacity: 0.85; margin-left: 4px; }
      .mom-actions { padding: 0 14px 12px; }
      .mom-note { margin-top: 14px; font-size: 12px; }
      @media (max-width: 800px) { .mom-row { grid-template-columns: 24px 30px 1fr 70px; } .mom-num, .mom-verdict { display: none; } }
    `,
  ],
})
export class Markets implements OnInit, OnDestroy {
  api = inject(Api);
  feedback = inject(Feedback);
  stocks = signal<Stock[]>([]);
  watch = signal<Stock[]>([]);
  search = signal('');
  sector = signal('');
  watchOnly = signal(false);
  sort = signal('symbol');
  page = signal(1);
  loading = signal(false);
  live = signal(false);
  error = signal('');
  pending = signal('');
  listName = 'My Watchlist';
  watchlistNames = signal<string[]>(['My Watchlist']);
  private watchlistRequest = 0;
  async selectWatchlist(name: string) {
    this.listName = name;
    this.watch.set([]);
    this.page.set(1);
    const request = ++this.watchlistRequest;
    try {
      const result = await this.api.get('/screener/watchlist' + query({ list: name }));
      if (request !== this.watchlistRequest || this.destroyed) return;
      this.watchlistNames.set(result.lists);
      this.watch.set(result.data);
    } catch (e) {
      this.error.set(message(e));
    }
  }
  selected = signal<Stock | null>(null);
  technical = signal<any>(null);
  technicalError = signal('');
  scanBusy = signal(false);
  scanStatus = signal('');
  scanPct = signal(0);
  momentum = signal<any[]>([]);
  momentumMode = signal(false);
  bestOnly = signal(false);
  expanded = signal('');
  momentumShown = computed(() =>
    this.bestOnly() ? this.momentum().filter((m) => m.score >= 80) : this.momentum(),
  );
  private scanTimer: any;
  private quoteRequest = 0;
  sectors = computed(() =>
    [
      ...new Set(
        this.stocks()
          .map((s) => s.sector)
          .filter(Boolean),
      ),
    ].sort(),
  );
  filtered = computed(() => {
    const q = this.search().trim().toLowerCase();
    const relevance = (stock: Stock) => {
      if (!q) return 0;
      const symbol = stock.symbol.toLowerCase();
      return symbol === q ? 0 : symbol.startsWith(q) ? 1 : symbol.includes(q) ? 2 : 3;
    };
    return (this.watchOnly() ? this.watch() : this.stocks())
      .filter(
        (s) =>
          (!this.sector() || s.sector === this.sector()) &&
          (!q || (s.symbol + ' ' + s.name + ' ' + s.company_name).toLowerCase().includes(q)),
      )
      .sort((a, b) =>
        relevance(a) - relevance(b) || (this.sort() === 'change'
          ? (b.change_pct ?? -Infinity) - (a.change_pct ?? -Infinity)
          : a.symbol.localeCompare(b.symbol)),
      );
  });
  pages = computed(() => Math.max(1, Math.ceil(this.filtered().length / 25)));
  visible = computed(() => this.filtered().slice((this.page() - 1) * 25, this.page() * 25));
  ngOnInit() {
    void this.load();
  }
  private destroyed = false;
  ngOnDestroy() {
    this.destroyed = true;
    clearTimeout(this.scanTimer);
  }
  async load() {
    this.loading.set(true);
    this.error.set('');
    try {
      const [s, w] = await Promise.all([
        this.api.get('/screener/all-instruments'),
        this.api.get('/screener/watchlist' + query({ list: this.listName })),
      ]);
      this.stocks.set(s.data);
      this.watchlistNames.set(w.lists);
      this.watch.set(w.data);
      if (!w.lists.includes(this.listName)) await this.selectWatchlist(w.lists[0]);
      await this.quotes();
    } catch (e) {
      this.error.set(message(e));
    } finally {
      this.loading.set(false);
    }
  }
  reset() {
    this.page.set(1);
    void this.quotes();
  }
  move(delta: number) {
    this.page.update((v) => v + delta);
    void this.quotes();
  }
  async quotes() {
    const id = ++this.quoteRequest;
    const symbols = this.visible()
      .map((s) => s.symbol)
      .join(',');
    if (!symbols) return;
    try {
      const d = await this.api.get('/screener/batch-quotes' + query({ symbols }));
      if (id !== this.quoteRequest) return;
      this.live.set(d.live);
      const patch = (rows: Stock[]) => rows.map((s) => ({ ...s, ...d.data[s.symbol] }));
      this.stocks.update(patch);
      this.watch.update(patch);
    } catch (e) {
      this.error.set(message(e));
    }
  }
  isWatched(symbol: string) {
    return this.watch().some((s) => s.symbol === symbol);
  }
  async toggle(s: Stock) {
    this.pending.set(s.symbol);
    const list = this.listName;
    try {
      if (this.isWatched(s.symbol)) {
        await this.api.delete(
          '/screener/watchlist/' + encodeURIComponent(s.symbol) + query({ list }),
        );
        if (list === this.listName)
          this.watch.update((rows) => rows.filter((r) => r.symbol !== s.symbol));
      } else {
        await this.api.post('/screener/watchlist', {
          symbol: s.symbol,
          list,
        });
        if (list === this.listName)
          this.watch.update((rows) => [...rows, { ...s, list_name: list }]);
      }
      this.feedback.notify('Watchlist updated.');
    } catch (e) {
      this.error.set(message(e));
    } finally {
      this.pending.set('');
    }
  }
  async details(s: Stock) {
    this.selected.set(s);
    this.technical.set(null);
    this.technicalError.set('');
    try {
      const d = await this.api.get('/screener/technicals' + query({ symbol: s.symbol }));
      if (this.selected()?.symbol === s.symbol) this.technical.set(d);
    } catch (e) {
      this.technicalError.set(message(e));
    }
  }
  isMetric(value: unknown): value is number {
    return typeof value === 'number';
  }
  mcap(cr: number | null) {
    if (cr == null) return '—';
    return cr >= 1000 ? '₹' + (cr / 1000).toFixed(1) + 'k Cr' : '₹' + cr + ' Cr';
  }
  openMomentum() {
    this.momentumMode.set(true);
    if (!this.scanBusy()) void this.scan(false);
  }
  async scan(force = false) {
    if (this.scanBusy()) return;
    this.scanBusy.set(true);
    this.error.set('');
    try {
      await this.api.post('/screener/momentum-scan', force ? { force: true } : {});
      await this.pollScan();
    } catch (e) {
      this.error.set(message(e));
      this.scanBusy.set(false);
    }
  }
  async pollScan() {
    try {
      const d = await this.api.get('/screener/momentum-scan');
      if (this.destroyed) return;
      if (d.results) this.momentum.set(d.results);
      this.scanPct.set(d.total ? Math.round((d.done / d.total) * 100) : 0);
      if (d.status === 'running') {
        this.scanStatus.set(
          `${d.stage || 'Scanning'} · ${d.done}/${d.total} · ${d.qualifiers} passed the screen so far`,
        );
        this.scanTimer = setTimeout(() => void this.pollScan(), 3000);
      } else {
        this.scanBusy.set(false);
        this.scanStatus.set('');
        if (d.error) this.error.set(d.error);
      }
    } catch (e) {
      this.scanBusy.set(false);
      this.error.set(message(e));
    }
  }
}
