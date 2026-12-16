/* ==========================================================================
   GenomePredict India - Real-Time Variant Investigation & Research Platform
   Plain JavaScript, no build step. Reads real data from Flask/SQLite APIs.
   ========================================================================== */

'use strict';

/* --------------------------------------------------------------- helpers */

const $  = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const nf = new Intl.NumberFormat('en-US');
const fmt = n => (n === null || n === undefined) ? '—' : nf.format(n);
const pct = (n, d) => d ? (n / d * 100).toFixed(2) + '%' : '—';

function bytes(n) {
  if (!n && n !== 0) return '—';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
}

const esc = s => String(s ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); if (j.detail) detail = j.detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

const loadingHTML = (msg = 'Loading…') =>
  `<div class="loading" role="status" aria-live="polite"><div class="spinner" aria-hidden="true"></div>${esc(msg)}</div>`;
const errorHTML = msg =>
  `<div class="error" role="alert"><strong>Could not load data.</strong><br>${esc(msg)}</div>`;
const emptyHTML = msg =>
  `<div class="empty">${esc(msg)}</div>`;

/* ----------------------------------------------------- shared UI chips */

const PRIO_CODE = {
  'High research priority': 3,
  'Moderate research priority': 2,
  'Low research priority': 1,
  'Insufficient evidence': 0,
};

function prioChip(label) {
  if (!label) return '<span class="muted">—</span>';
  const code = PRIO_CODE[label] !== undefined ? PRIO_CODE[label] : 0;
  const short = label.replace(' research priority', '');
  return `<span class="prio p${code}" title="${esc(label)}">${esc(short)}</span>`;
}

function scorePill(score) {
  if (score === null || score === undefined) {
    return '<span class="muted tiny">no score</span>';
  }
  return `<span class="score-pill${score < 0 ? ' neg' : ''}">${score > 0 ? '+' : ''}${score}</span>`;
}

function regionPill(region) {
  if (!region) return '<span class="muted">—</span>';
  const cls = region.startsWith('Coding') ? 'cds'
    : region.startsWith('Exonic') ? 'exon'
    : region === 'Intronic' ? 'intron' : 'inter';
  return `<span class="region-pill ${cls}">${esc(region)}</span>`;
}

function sigChip(sig) {
  if (!sig) return '<span class="muted tiny">no record</span>';
  const s = sig.toLowerCase();
  const cls = s.includes('conflict') ? 'conflict'
    : s.includes('pathogenic') && !s.includes('benign') ? 'path'
    : s.includes('benign') ? 'benign'
    : s.includes('uncertain') ? 'vus' : '';
  return `<span class="sig ${cls}">${esc(sig)}</span>`;
}

function starRating(n) {
  if (n === null || n === undefined) return '<span class="muted">—</span>';
  let out = '';
  for (let i = 0; i < 4; i++) out += i < n ? '★' : '<span class="off">★</span>';
  return `<span class="stars" title="ClinVar review status: ${n} of 4 stars">${out}</span>`;
}

function evBadge(kind) {
  const map = {
    'database-reported assertion': ['ev-db', 'Database assertion'],
    'database-reported assertion by submitters': ['ev-db', 'Database assertion'],
    'computational prediction': ['ev-pred', 'Prediction'],
    'computational annotation': ['ev-pred', 'Computational'],
    'computational annotation against transcript models': ['ev-pred', 'Computational'],
    'positional annotation': ['ev-pos', 'Positional'],
    'live external lookup': ['ev-live', 'Live external'],
  };
  const [cls, label] = map[kind] || ['ev-pos', kind || 'Evidence'];
  return `<span class="ev ${cls}">${esc(label)}</span>`;
}

/* ----------------------------------------- research workspace pinboard */

const PIN_KEY = 'gp_pinned_variants_v1';
const NOTE_KEY = 'gp_pinned_notes_v1';

function getPinned() {
  try { return JSON.parse(localStorage.getItem(PIN_KEY) || '[]'); } catch (_) { return []; }
}
function savePinned(list) {
  localStorage.setItem(PIN_KEY, JSON.stringify(list));
  updatePinCounts();
}
function getNotes() {
  try { return JSON.parse(localStorage.getItem(NOTE_KEY) || '{}'); } catch (_) { return {}; }
}
function saveNotes(obj) {
  localStorage.setItem(NOTE_KEY, JSON.stringify(obj));
}

function variantKey(v) {
  return `${v.chrom}:${v.pos}:${v.ref}>${v.alt}`;
}

function isPinned(v) {
  const k = variantKey(v);
  return getPinned().some(item => variantKey(item) === k);
}

function togglePin(v) {
  const k = variantKey(v);
  const list = getPinned();
  const idx = list.findIndex(item => variantKey(item) === k);
  let nowPinned;
  if (idx >= 0) {
    list.splice(idx, 1);
    nowPinned = false;
  } else {
    list.unshift({
      id: v.id || `chr${v.chrom}:${v.pos}:${v.ref}>${v.alt}`,
      chrom: v.chrom,
      pos: Number(v.pos),
      ref: v.ref,
      alt: v.alt,
      gene_name: v.gene_name || null,
      priority_category: v.priority_category || null,
      priority_score: v.priority_score ?? null,
    });
    nowPinned = true;
  }
  savePinned(list);
  if (currentRoute() === '/reports') renderReportsWorkspace();
  return nowPinned;
}

function updatePinCounts() {
  const n = getPinned().length;
  const navB = $('#nav-pin-count');
  const topB = $('#topbar-pin-count');
  if (navB) { navB.textContent = n; navB.hidden = n === 0; }
  if (topB) { topB.textContent = n; }
}

const LIT_PIN_KEY = 'gp_pinned_literature_v1';

function getPinnedLit() {
  try { return JSON.parse(localStorage.getItem(LIT_PIN_KEY) || '[]'); } catch (_) { return []; }
}
function savePinnedLit(list) {
  localStorage.setItem(LIT_PIN_KEY, JSON.stringify(list));
}
function isLitPinned(pmid) {
  const s = String(pmid || '');
  return getPinnedLit().some(x => String(x.pmid) === s);
}
function togglePinLit(art) {
  const s = String(art.pmid || '');
  if (!s) return false;
  const list = getPinnedLit();
  const idx = list.findIndex(x => String(x.pmid) === s);
  let nowPinned;
  if (idx >= 0) {
    list.splice(idx, 1);
    nowPinned = false;
  } else {
    list.unshift({
      pmid: s,
      title: art.title || `PubMed ${s}`,
      authors: art.authors || (art.first_author ? [art.first_author] : []),
      first_author: art.first_author || null,
      journal: art.journal || '',
      pubyear: art.pubyear || null,
      pubdate: art.pubdate || '',
      abstract: art.abstract || null,
      doi: art.doi || null,
      url: art.url || `https://pubmed.ncbi.nlm.nih.gov/${s}/`,
      evidence_scope: art.evidence_scope || 'general_background',
      evidence_scope_label: art.evidence_scope_label || 'General Background Research',
      match_reason: art.match_reason || '',
    });
    nowPinned = true;
  }
  savePinnedLit(list);
  if (currentRoute() === '/reports') renderReportsWorkspace();
  return nowPinned;
}

function scopeBadge(scope, label) {
  const s = scope || 'general_background';
  const lbl = label || (s === 'variant_direct' ? 'Direct Variant Mention' : (s === 'gene_associated' ? 'Gene-Associated Study' : 'General Background Research'));
  return `<span class="scope-badge ${esc(s)}">${esc(lbl)}</span>`;
}

function renderLitListHTML(articles, emptyMsg = 'No matching PubMed articles.') {
  if (!articles || !articles.length) {
    return `<div class="panel-body tiny muted">${esc(emptyMsg)}</div>`;
  }
  return `<div class="lit-list">${articles.map((art, i) => {
    const pinned = isLitPinned(art.pmid);
    const auList = art.authors && art.authors.length ? art.authors : (art.first_author ? [art.first_author] : []);
    const auText = auList.length > 3 ? `${auList.slice(0, 3).join(', ')}, et al.` : auList.join(', ');
    const yr = art.pubyear ? String(art.pubyear) : (art.pubdate || '');
    return `<div class="lit-item" data-scope="${esc(art.evidence_scope || 'general_background')}">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap">
        <div style="flex:1 1 320px">
          <a class="lit-title" href="${esc(art.url)}" target="_blank" rel="noopener">${esc(art.title)} &nearr;</a>
          <div class="tiny muted" style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">
            ${scopeBadge(art.evidence_scope, art.evidence_scope_label)}
            <span class="badge">PMID ${esc(art.pmid)}</span>
            ${auText ? `<span>${esc(auText)}</span>` : ''}
            ${art.journal ? `<span>&middot; <em>${esc(art.journal)}</em></span>` : ''}
            ${yr ? `<span>(${esc(yr)})</span>` : ''}
            ${art.doi ? `<a href="https://doi.org/${encodeURIComponent(art.doi)}" target="_blank" rel="noopener">DOI &nearr;</a>` : ''}
            ${srcTag('external_live_api')}
          </div>
          ${art.match_reason ? `<div class="tiny muted" style="margin-top:4px">${esc(art.match_reason)}</div>` : ''}
        </div>
        <button type="button" class="btn btn-sm btn-pin lit-pin-btn ${pinned ? 'pinned' : ''}" data-lidx="${i}">${pinned ? 'In Report' : '+ Add to Report'}</button>
      </div>
      ${art.abstract ? `<details class="lit-abstract"><summary>Read Abstract</summary><p>${esc(art.abstract)}</p></details>` : ''}
    </div>`;
  }).join('')}</div>`;
}

const HIST_INV_KEY = 'gp_recent_investigations_v1';
const HIST_REP_KEY = 'gp_recent_reports_v1';

function getInvHistory() {
  try { return JSON.parse(localStorage.getItem(HIST_INV_KEY) || '[]'); } catch (_) { return []; }
}
function recordInvHistory(d) {
  if (!d || !d.A_variant_identification) return;
  const A = d.A_variant_identification;
  const B = d.B_gene_information || {};
  const G = d.G_research_summary || {};
  const comp = d.evidence_completeness_report || {};
  const entry = {
    id: A.variant_id.value,
    chrom: A.chromosome.value,
    pos: Number(A.position.value),
    ref: A.ref.value,
    alt: A.alt.value,
    assembly: 'GRCh38',
    gene_symbol: (B.gene_symbol && B.gene_symbol.value) || null,
    matched: Boolean(A.indigenomes_match && A.indigenomes_match.matched),
    priority_category: (G.evaluated_priority && G.evaluated_priority.category) || null,
    completeness_pct: comp.completeness_pct ?? null,
    investigated_at_utc: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
  };
  const key = `${entry.chrom}:${entry.pos}:${entry.ref}>${entry.alt}`;
  const list = getInvHistory().filter(x => `${x.chrom}:${x.pos}:${x.ref}>${x.alt}` !== key);
  list.unshift(entry);
  localStorage.setItem(HIST_INV_KEY, JSON.stringify(list.slice(0, 8)));
}

function getReportHistory() {
  try { return JSON.parse(localStorage.getItem(HIST_REP_KEY) || '[]'); } catch (_) { return []; }
}
function recordReportHistory(entry) {
  if (!entry) return;
  const item = {
    ...entry,
    generated_at_utc: entry.generated_at_utc || new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
  };
  const list = getReportHistory();
  list.unshift(item);
  localStorage.setItem(HIST_REP_KEY, JSON.stringify(list.slice(0, 8)));
}

function bindLitPinButtons(container, articles) {
  $$('.lit-pin-btn', container).forEach(btn => {
    btn.addEventListener('click', () => {
      const art = articles[Number(btn.dataset.lidx)];
      if (!art) return;
      const now = togglePinLit(art);
      btn.classList.toggle('pinned', now);
      btn.textContent = now ? 'In Report' : '+ Add to Report';
    });
  });
}

/* ---------------------------------------------------------------- router */

const ROUTES = ['/', '/investigate', '/evidence', '/ml', '/reports', '/about'];
const LEGACY_REDIRECTS = {
  '/explorer': '/investigate',
  '/annotation-explorer': '/investigate',
  '/priority-explorer': '/investigate',
  '/annotation': '/evidence',
  '/priority': '/',
  '/recommendations': '/',
  '/dataset': '/about',
  '/methodology': '/about',
  '/statistics': '/about',
  '/chromosomes': '/about',
  '/snp-indel': '/about',
};
const loaded = {};

function currentRoute() {
  const raw = location.hash.replace(/^#/, '') || '/';
  if (ROUTES.includes(raw)) return raw;
  if (LEGACY_REDIRECTS[raw]) return LEGACY_REDIRECTS[raw];
  return '/';
}

function navigate() {
  const raw = location.hash.replace(/^#/, '') || '/';
  if (LEGACY_REDIRECTS[raw]) {
    location.replace('#' + LEGACY_REDIRECTS[raw]);
    return;
  }
  const route = currentRoute();
  $$('.view').forEach(v => v.classList.toggle('active', v.id === `view-${route}`));
  $$('.nav-item').forEach(a => {
    const active = a.dataset.route === route;
    a.classList.toggle('active', active);
    if (active) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  $('#sidebar').classList.remove('open');
  $('#menuBtn').setAttribute('aria-expanded', 'false');
  window.scrollTo({ top: 0, behavior: 'instant' });

  if (route === '/reports') {
    renderReportsWorkspace();
    return;
  }
  if (!loaded[route]) {
    loaded[route] = true;
    const fn = PAGES[route];
    if (fn) fn().catch(err => console.error(route, err));
  } else if (route === '/') {
    refreshDashboardDynamic();
  }
}

function goInvestigate(opts = {}) {
  invPresetState = opts;
  location.hash = '#/investigate';
  if (loaded['/investigate'] && window.applyInvestigationPreset) {
    window.applyInvestigationPreset(opts);
  }
}

function srcTag(source) {
  const map = {
    original_dataset: ['orig', 'Original Dataset'],
    pipeline_derived: ['pipe', 'Pipeline Derived'],
    external_database: ['extdb', 'External DB'],
    external_live_api: ['live', 'Live External API'],
    unavailable: ['unavail', 'Unavailable'],
    user_input: ['user', 'Query Input'],
  };
  const [cls, label] = map[source] || ['unavail', source || 'Unknown'];
  return `<span class="src-tag ${cls}">${esc(label)}</span>`;
}

/* =========================================================================
   GLOBAL OMNI-SEARCH
   ========================================================================= */

function wireOmniSearch() {
  const form = $('#omni-form');
  const fb = $('#omni-feedback');
  if (!form) return;

  form.addEventListener('submit', async e => {
    e.preventDefault();
    const q = ($('#omni-input').value || '').trim();
    if (!q) return;
    fb.hidden = false;
    fb.innerHTML = 'Searching IndiGenomes…';

    try {
      const r = await api('/api/search?q=' + encodeURIComponent(q));
      if (r.kind === 'variant') {
        fb.hidden = true;
        goInvestigate({
          tab: 'single',
          variant: { chrom: r.chrom, pos: r.pos, ref: r.ref, alt: r.alt, assembly: 'GRCh38' },
        });
      } else if (r.kind === 'region') {
        fb.hidden = true;
        goInvestigate({
          tab: 'catalogue',
          chrom: r.chrom, posMin: r.pos_min, posMax: r.pos_max,
          category: '', sort: 'position', order: 'asc', presetKey: 'custom',
        });
      } else if (r.kind === 'gene' && r.genes && r.genes.length) {
        if (r.genes.length === 1 || (r.genes[0].gene_name || '').toUpperCase() === q.toUpperCase()) {
          fb.hidden = true;
          goInvestigate({
            tab: 'catalogue',
            gene: r.genes[0].gene_name || r.genes[0].gene_id,
            category: '', sort: 'score', order: 'desc', presetKey: 'custom',
          });
        } else {
          fb.innerHTML = `<span>Matching genes:</span> ` + r.genes.map(g =>
            `<button type="button" class="chip-btn omni-gene" data-gene="${esc(g.gene_name || g.gene_id)}">
              ${esc(g.gene_name || g.gene_id)} <span class="muted">(${esc(g.chrom)})</span>
            </button>`).join('');
          $$('.omni-gene', fb).forEach(b => b.addEventListener('click', () => {
            fb.hidden = true;
            goInvestigate({ tab: 'catalogue', gene: b.dataset.gene, category: '', sort: 'score', order: 'desc', presetKey: 'custom' });
          }));
        }
      } else {
        fb.innerHTML = `<span>No matching gene, coordinate, or ClinVar ID found for <code>${esc(q)}</code>.
          Try formats like <code>BRCA2</code>, <code>chr13:32338167:C&gt;G</code>, or <code>chr17:43044295-43125483</code>.</span>`;
      }
    } catch (err) {
      fb.innerHTML = `<span class="error" style="padding:0">${esc(err.message)}</span>`;
    }
  });
}

/* =========================================================================
   1. PAGE: DASHBOARD
   ========================================================================= */

function renderDashboardActivity() {
  const invHost = $('#dash-recent-investigations');
  const repHost = $('#dash-recent-reports');
  const clrBtn = $('#dash-clear-hist');
  if (invHost) {
    const invs = getInvHistory();
    if (clrBtn) clrBtn.hidden = invs.length === 0;
    invHost.innerHTML = invs.length
      ? invs.map((x, idx) => `<div class="dash-list-row">
          <div>
            <div>
              <strong class="mono">${esc(x.id)}</strong>
              ${x.gene_symbol ? `<span class="gene-name" style="margin-left:6px">${esc(x.gene_symbol)}</span>` : ''}
              ${x.matched ? '<span class="badge Insertion" style="margin-left:6px">In IndiGenomes</span>' : ''}
            </div>
            <div class="tiny muted">
              ${x.priority_category ? esc(x.priority_category) : 'Evaluated'}
              ${x.completeness_pct !== null && x.completeness_pct !== undefined ? ` &middot; ${esc(String(x.completeness_pct))}% coverage` : ''}
              &middot; <span class="mono">${esc(x.investigated_at_utc)}</span>
            </div>
          </div>
          <button type="button" class="btn btn-sm dash-reopen-inv" data-idx="${idx}">Open &rarr;</button>
        </div>`).join('')
      : emptyHTML('No variant investigations recorded in this browser yet. Use "Investigate a Variant" to start.');

    $$('.dash-reopen-inv', invHost).forEach(b => b.addEventListener('click', () => {
      const item = invs[Number(b.dataset.idx)];
      if (!item) return;
      goInvestigate({ tab: 'single', variant: { chrom: item.chrom, pos: item.pos, ref: item.ref, alt: item.alt, assembly: item.assembly || 'GRCh38' } });
    }));
  }

  if (repHost) {
    const reps = getReportHistory();
    repHost.innerHTML = reps.length
      ? reps.map((r, idx) => `<div class="dash-list-row">
          <div>
            <div>
              <strong>${esc(r.title || r.variant_id || 'Report')}</strong>
              <span class="badge" style="margin-left:6px">${esc(r.kind || 'Report')}</span>
            </div>
            <div class="tiny muted">
              ${r.variant_count ? `${fmt(r.variant_count)} variant(s)` : ''}
              ${r.literature_count ? ` &middot; ${fmt(r.literature_count)} PubMed ref(s)` : ''}
              &middot; <span class="mono">${esc(r.generated_at_utc)}</span>
            </div>
          </div>
          ${r.kind === 'Variant PDF' && r.chrom
            ? `<button type="button" class="btn btn-sm dash-open-rep-var" data-idx="${idx}">Investigate</button>`
            : `<a class="btn btn-sm" href="#/reports">Reports</a>`}
        </div>`).join('')
      : emptyHTML('No reports generated in this browser yet. Run an investigation to download a PDF report or compile one in Research Reports.');

    $$('.dash-open-rep-var', repHost).forEach(b => b.addEventListener('click', () => {
      const item = reps[Number(b.dataset.idx)];
      if (!item || !item.chrom) return;
      goInvestigate({ tab: 'single', variant: { chrom: item.chrom, pos: item.pos, ref: item.ref, alt: item.alt, assembly: item.assembly || 'GRCh38' } });
    }));
  }
}

function refreshDashboardDynamic() {
  renderDashboardActivity();
}

async function pageDashboard() {
  renderDashboardActivity();
  const dsHost = $('#dash-dataset-info');
  if (dsHost) dsHost.innerHTML = loadingHTML('Loading dataset metadata…');

  // Wire primary action immediately
  const primaryBtn = $('#dash-primary-cta');
  if (primaryBtn) {
    primaryBtn.addEventListener('click', () => goInvestigate({ tab: 'single' }));
  }

  const clrHistBtn = $('#dash-clear-hist');
  if (clrHistBtn) {
    clrHistBtn.addEventListener('click', () => {
      localStorage.removeItem(HIST_INV_KEY);
      renderDashboardActivity();
    });
  }

  try {
    const [s, ds, ann, chromList, chroms] = await Promise.all([
      api('/api/summary'),
      api('/api/dataset'),
      api('/api/annotation/status'),
      api('/api/chromosome-list').catch(() => null),
      api('/api/chromosomes').catch(() => null),
    ]);

    const types = [['SNV', s.snv], ['Deletion', s.deletion], ['Insertion', s.insertion], ['MNV', s.mnv], ['Complex', s.complex]];
    drawChart('chart-types', c => barConfig(c, {
      labels: types.map(t => t[0]), horizontal: true,
      series: [{ label: 'Sites', values: types.map(t => t[1]), color: '--accent' }],
      endLabel: i => `${fmt(types[i][1])}`,
    }));
    if (chroms && chroms.items) {
      drawChart('chart-chroms', c => barConfig(c, {
        labels: chroms.items.map(r => r.chrom),
        series: [{ label: 'Sites', values: chroms.items.map(r => r.records), color: '--accent' }],
        title: l => `Chromosome ${l}`,
      }));
    }

    if (chromList && chromList.primary && $('#qv-chrom-list')) {
      $('#qv-chrom-list').innerHTML = chromList.primary
        .map(r => `<option value="${esc(r.chrom)}">chr${esc(r.chrom)} (${fmt(r.records)} sites)</option>`).join('');
    }

    const annMeta = ann.meta || {};

    const dlRow = pairs => `<div class="deflist">${pairs.map(([k, val, mono]) => `
      <div class="drow"><div class="dk">${esc(k)}</div><div class="dv ${mono ? 'mono' : ''}">${val}</div></div>`).join('')}</div>`;

    if (dsHost) {
      dsHost.innerHTML = dlRow([
        ['Source Catalogue', `${esc(s.file_name)} (${fmt(s.total_records)} unique sites, ${fmt(s.distinct_contigs)} contigs)`, false],
        ['Reference Assembly', esc(s.assembly), false],
        ['Variant Composition', `${fmt(s.snv)} SNVs · ${fmt(s.insertion)} insertions · ${fmt(s.deletion)} deletions · ${fmt(s.mnv)} MNVs`, false],
        ['Catalogue Processed', esc(ds.generated_at_utc || 'Unavailable'), true],
        ['Ensembl GTF / ClinVar Updated', `GTF rel ${esc(annMeta.ensembl_release || '—')} (${esc(annMeta.annotated_at_utc || '—')}) · ClinVar ${esc(annMeta.clinvar_file_date || '—')}`, true],
      ]);
    }
  } catch (err) {
    if (dsHost) dsHost.innerHTML = errorHTML(err.message);
  }
}

/* =========================================================================
   2. PAGE: VARIANT INVESTIGATION
   ========================================================================= */

let invState = { page: 1, pageSize: 25 };
let invPresetState = null;

function switchInvTab(tab) {
  $$('.tab-btn[data-inv-tab]').forEach(b => {
    const active = b.dataset.invTab === tab;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
  });
  $('#inv-pane-single').hidden = tab !== 'single';
  $('#inv-pane-catalogue').hidden = tab !== 'catalogue';
  const litPane = $('#inv-pane-literature');
  if (litPane) litPane.hidden = tab !== 'literature';
}

function validateVariantClient(chrom, pos, ref, alt, assembly) {
  const errs = [];
  if (!chrom) errs.push('Chromosome is required.');
  if (!pos) errs.push('Genomic position is required.');
  else if (!/^\d+$/.test(String(pos).replace(/,/g, '')) || parseInt(String(pos).replace(/,/g, ''), 10) < 1) {
    errs.push('Genomic position must be a positive integer.');
  }
  if (!ref) errs.push('Reference allele (REF) is required.');
  else if (ref.includes(',')) errs.push('Reference allele (REF) must be a single sequence (no commas).');
  else if (!/^[ACGTNacgtn]+$/.test(ref)) errs.push('REF must contain only A, C, G, T, or N bases.');
  if (!alt) errs.push('Alternate allele (ALT) is required.');
  else if (alt.includes(',')) errs.push('Multiallelic comma-separated ALT alleles must be investigated one alternate allele at a time.');
  else if (!/^[ACGTNacgtn]+$/.test(alt)) errs.push('ALT must contain only A, C, G, T, or N bases.');
  if (ref && alt && ref.toUpperCase() === alt.toUpperCase()) {
    errs.push('Alternate allele (ALT) must differ from Reference allele (REF).');
  }
  if (assembly !== 'GRCh38') {
    errs.push('Only GRCh38 is currently supported (IndiGenomes, ClinVar GRCh38, and gnomAD v4 use GRCh38).');
  }
  return errs;
}

async function runSingleVariantInvestigation(chrom, pos, ref, alt, assembly = 'GRCh38', fetchExternal = true, forceRefresh = false, recordHistory = true) {
  switchInvTab('single');
  $('#qv-chrom').value = chrom;
  $('#qv-pos').value = pos;
  $('#qv-ref').value = ref.toUpperCase();
  $('#qv-alt').value = alt.toUpperCase();
  $('#qv-assembly').value = assembly;
  $('#qv-ext').checked = fetchExternal;
  if ($('#qv-refresh')) $('#qv-refresh').checked = forceRefresh;

  const valBox = $('#qv-validation');
  const out = $('#qv-result');
  const submitBtn = $('#qv-submit');

  const clientErrs = validateVariantClient(chrom.trim(), String(pos).trim(), ref.trim(), alt.trim(), assembly);
  if (clientErrs.length) {
    valBox.hidden = false;
    valBox.textContent = clientErrs.join(' ');
    out.innerHTML = '';
    return;
  }
  valBox.hidden = true;
  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.textContent = 'Investigating…';
  }
  out.innerHTML = loadingHTML(
    fetchExternal
      ? 'Looking up the variant in IndiGenomes, VEP, ClinVar, gnomAD and PubMed…'
      : 'Looking up the variant in the local databases…'
  );

  try {
    const d = await api('/api/investigate/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chrom: chrom.trim(),
        pos: String(pos).trim(),
        ref: ref.trim(),
        alt: alt.trim(),
        assembly,
        fetch_external: fetchExternal,
        force_refresh: forceRefresh,
      }),
    });
    renderSingleInvestigationResult(d);
    if (recordHistory) recordInvHistory(d);
  } catch (err) {
    valBox.hidden = false;
    valBox.textContent = err.message;
    out.innerHTML = '';
  } finally {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = 'Investigate Variant';
    }
  }
}

/* The decision threshold tuned on the training folds. The metrics on the Machine
   Learning page are measured at it, so predictions use the same one. */
let mlThresholdCache = null;
async function mlThreshold() {
  if (mlThresholdCache === null) {
    const r = await api('/api/ml/results');
    mlThresholdCache = r.models.context_plus_consequence.logistic_regression.tuned_threshold;
  }
  return mlThresholdCache;
}

/* Scores the variant with the saved model, using the same feature encoding as
   src/ml/dataset.py. Needs a VEP consequence, the model's main input. */
async function renderVariantPrediction(A, B, D, cv) {
  const host = $('#qv-ml');
  if (!D.vep_consequence || !D.impact_category) {
    host.innerHTML = '<div class="panel-body tiny muted">No prediction: the model needs a VEP consequence, and none is available for this variant.</div>';
    return;
  }
  const type = A.variant_type.value;
  const len = Math.abs(A.variant_type.length_change || 0);
  const indel = type === 'Insertion' || type === 'Deletion';
  const regions = { 'Coding exon (CDS)': 'Coding exon', 'Exonic (UTR or non-coding)': 'Exonic UTR/non-coding' };
  const region = B.genomic_region.value;
  const q = new URLSearchParams({
    variant_type: type,
    region_label: regions[region] || region || 'Unannotated',
    gene_biotype: B.gene_biotype.value || 'none',
    indel_frame: !indel ? 'not_an_indel' : (len % 3 ? 'frame_shifting' : 'in_frame'),
    vep_consequence: D.vep_consequence,
    vep_impact: D.impact_category,
    abs_length_change: String(len),
    n_genes: String(B.overlapping_genes || 0),
  });
  try {
    const [r, cutoff] = await Promise.all([api('/api/ml/inspect?' + q.toString()), mlThreshold()]);
    if (!host.isConnected) return;
    const p = r.model_probability_pathogenic_label;
    const says = p >= cutoff ? 'pathogenic' : 'benign';
    const labelled = cv && /pathogenic|benign/i.test(cv.clinical_significance || '') && !/conflicting/i.test(cv.clinical_significance);
    host.innerHTML = `
      <div class="panel-body">
        <span class="sig ${says === 'pathogenic' ? 'path' : 'benign'}">Predicted ${esc(says)}</span>
        <div class="ml-prob"><b>${mlNum(p)}</b> <span class="muted">model score (pathogenic at ${mlNum(cutoff, 2)} or above)</span></div>
        <div class="comp-bar-wrap" style="width:100%"><div class="comp-bar" style="width:${(p * 100).toFixed(1)}%"></div></div>
        <p class="tiny muted" style="margin-top:10px">Logistic regression on region, variant type and VEP consequence.
          ${labelled ? 'This variant has a ClinVar label, so it may have been in the training data. ' : ''}<a href="#/ml">About the model</a></p>
      </div>`;
  } catch (err) {
    if (host.isConnected) host.innerHTML = errorHTML(err.message);
  }
}

function renderSingleInvestigationResult(d) {
  const out = $('#qv-result');
  const A = d.A_variant_identification;
  const B = d.B_gene_information;
  const C = d.C_clinical_evidence;
  const D = d.D_functional_evidence;
  const E = d.E_population_evidence;
  const G = d.G_research_summary;

  const dl = pairs => `<div class="deflist">${pairs.map(([k, val]) => `
    <div class="drow">
      <div class="dk">${esc(k)}</div>
      <div class="dv">${val === null || val === undefined || val === '' ? '<span class="muted">Not available</span>' : val}</div>
    </div>`).join('')}</div>`;

  const pinItem = {
    id: A.variant_id.value,
    chrom: A.chromosome.value,
    pos: A.position.value,
    ref: A.ref.value,
    alt: A.alt.value,
    gene_name: B.gene_symbol.value || null,
    priority_category: G.evaluated_priority.category,
    priority_score: G.evaluated_priority.score,
  };
  const pinned = isPinned(pinItem);

  const cv = C.clinvar_local || C.clinvar_live;
  const prio = G.evaluated_priority;
  const lit = d.H_scientific_literature || {};
  const gnomad = E.gnomad_summary || {};
  const failed = Object.values(d.external_services_status || {}).filter(x => x.status === 'unavailable');

  const pred = x => x && x.prediction
    ? `${esc(x.prediction.replace(/_/g, ' '))} (${x.score ?? '—'})` : '<span class="muted">Not scored</span>';
  const freq = x => x
    ? `${x.af === 0 ? '0' : Number(x.af).toExponential(2)} <span class="muted tiny">(${fmt(x.ac)} of ${fmt(x.an)} alleles)</span>` : null;
  const gnomadRows = gnomad.matched
    ? [['gnomAD exomes', freq(gnomad.exome)], ['gnomAD genomes', freq(gnomad.genome)]].filter(r => r[1])
    : [['gnomAD frequency', gnomad.status === 'not_found' ? 'Not found in gnomAD v4' : '<span class="muted">Not available</span>']];

  out.innerHTML = `
    <div class="qv-banner">
      <div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <h2>${esc(A.variant_id.value)}</h2>
          ${B.gene_symbol.value ? `<button type="button" class="link-btn" id="qv-gene-filter" data-gene="${esc(B.gene_symbol.value)}" title="List variants in this gene">${esc(B.gene_symbol.value)}</button>` : ''}
          ${A.indigenomes_match.matched
            ? '<span class="badge Insertion">In IndiGenomes</span>'
            : '<span class="badge cls">Not in IndiGenomes</span>'}
        </div>
        <p class="tiny" style="margin-top:4px">${Object.entries(d.external_links || {}).map(([k, u]) =>
          `<a href="${esc(u)}" target="_blank" rel="noopener">${esc({ clinvar: 'ClinVar', ensembl_gene: 'Ensembl gene', ensembl_region: 'Ensembl region', gnomad: 'gnomAD', ucsc: 'UCSC' }[k] || k.replace(/_/g, ' '))}</a>`
        ).join(' &middot; ')}</p>
      </div>
      <div class="head-actions">
        <button type="button" class="btn btn-sm btn-primary" id="qv-pdf-btn">Download PDF Report</button>
        <button type="button" class="btn btn-sm btn-pin ${pinned ? 'pinned' : ''}" id="qv-pin-btn">${pinned ? 'Pinned in Report' : '+ Pin to Report'}</button>
      </div>
    </div>
    ${failed.length ? `<div class="notice notice-warn">Could not reach ${esc(failed.map(x => x.label).join(', '))}. Results from there are missing below.</div>` : ''}

    <div class="grid-2">
      <div class="panel">
        <div class="panel-head"><h3>Machine Learning Prediction</h3></div>
        <div id="qv-ml">${loadingHTML('Scoring…')}</div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Research Priority</h3></div>
        <div class="panel-body">
          ${prioChip(prio.category)}
          <p class="why" style="margin-top:8px">${esc(prio.rule_summary || prio.explanation)}</p>
        </div>
        ${prio.score_components && prio.score_components.length ? `
          <table class="score-table" style="border-top:1px solid var(--border-soft)">
            ${prio.score_components.map(c => `<tr>
              <td>${esc(c.factor)}</td>
              <td>${c.contribution > 0 ? '+' : ''}${c.contribution}</td>
            </tr>`).join('')}
            <tr class="total"><td>Priority score</td><td>${prio.score}</td></tr>
          </table>` : ''}
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-head"><h3>Annotation</h3></div>
        ${dl([
          ['Gene', B.gene_symbol.value ? `${esc(B.gene_symbol.value)} <span class="muted tiny">${esc((B.gene_biotype.value || '').replace(/_/g, ' '))}</span>` : null],
          ['Region', B.genomic_region.value ? regionPill(B.genomic_region.value) : null],
          ['Consequence', D.vep_consequence ? esc(D.vep_consequence.replace(/_/g, ' ')) : null],
          ['VEP impact', D.impact_category ? esc(D.impact_category) : null],
          ...(D.amino_acids ? [['Amino acid change', `${esc(D.amino_acids)} at position ${esc(D.protein_position || '—')}`]] : []),
          ['SIFT', pred(D.predictions && D.predictions.sift)],
          ['PolyPhen-2', pred(D.predictions && D.predictions.polyphen)],
          ...gnomadRows,
        ])}
      </div>
      <div class="panel">
        <div class="panel-head"><h3>ClinVar</h3></div>
        ${cv ? dl([
          ['Significance', sigChip(cv.clinical_significance)],
          ['Review status', `${starRating(cv.review_stars)} <span class="muted tiny">${esc(cv.review_status || '')}</span>`],
          ['Conditions', esc((cv.conditions || 'Not provided').split('|').join('; '))],
          ['Record', `<a href="${esc(cv.source_link)}" target="_blank" rel="noopener">Variation ${esc(cv.variation_id)} &nearr;</a>`],
        ]) : '<div class="panel-body tiny muted">No ClinVar record for this variant.</div>'}
      </div>
    </div>

    <div class="panel" id="qv-lit-panel">
      <div class="panel-head row-between">
        <h3>Literature (PubMed)</h3>
        <button type="button" class="btn btn-sm" id="qv-lit-explore">Search more papers</button>
      </div>
      ${(lit.articles && lit.articles.length)
        ? renderLitListHTML(lit.articles)
        : `<div class="panel-body tiny muted">${esc(lit.error || lit.note || 'No matching PubMed publications found.')}</div>`}
    </div>
  `;

  renderVariantPrediction(A, B, D, cv);

  $('#qv-pdf-btn').addEventListener('click', async () => {
    const pdfBtn = $('#qv-pdf-btn');
    const origTxt = pdfBtn.textContent;
    pdfBtn.disabled = true;
    pdfBtn.textContent = 'Generating PDF…';
    try {
      const resp = await fetch('/api/investigate/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          investigation: d,
          note: (getNotes()[variantKey(pinItem)] || ''),
        }),
      });
      if (!resp.ok) {
        let msg = `PDF generation failed (HTTP ${resp.status})`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) msg = errJson.detail;
        } catch (_) {}
        throw new Error(msg);
      }
      const blob = await resp.blob();
      const safeVid = String(A.variant_id.value || 'variant').replace(/[^A-Za-z0-9._-]+/g, '_');
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = dlUrl;
      a.download = `GenomePredict_${safeVid}_Research_Report.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(dlUrl);
      recordReportHistory({
        kind: 'Variant PDF',
        title: `${A.variant_id.value}${B.gene_symbol && B.gene_symbol.value ? ' (' + B.gene_symbol.value + ')' : ''}`,
        variant_id: A.variant_id.value,
        chrom: A.chromosome.value,
        pos: A.position.value,
        ref: A.ref.value,
        alt: A.alt.value,
        assembly: 'GRCh38',
        variant_count: 1,
        literature_count: (lit.articles && lit.articles.length) || 0,
      });
    } catch (err) {
      const valBox = $('#qv-validation');
      if (valBox) {
        valBox.hidden = false;
        valBox.textContent = err.message;
      }
    } finally {
      pdfBtn.disabled = false;
      pdfBtn.textContent = origTxt;
    }
  });

  $('#qv-pin-btn').addEventListener('click', () => {
    const now = togglePin(pinItem);
    const btn = $('#qv-pin-btn');
    btn.classList.toggle('pinned', now);
    btn.textContent = now ? 'Pinned in Report' : '+ Pin to Report';
  });

  const gBtn = $('#qv-gene-filter');
  if (gBtn) {
    gBtn.addEventListener('click', () => {
      switchInvTab('catalogue');
      applyPresetFields({ gene: gBtn.dataset.gene, category: '', sort: 'score', order: 'desc', presetKey: 'custom' });
      loadInvestigationVariants();
    });
  }

  const litPanel = $('#qv-lit-panel');
  if (litPanel && lit.articles && lit.articles.length) {
    bindLitPinButtons(litPanel, lit.articles);
  }
  const litExpBtn = $('#qv-lit-explore');
  if (litExpBtn) {
    litExpBtn.addEventListener('click', () => {
      switchInvTab('literature');
      const g = B.gene_symbol.value || '';
      const v = (A.indigenomes_match.rsids_external && A.indigenomes_match.rsids_external[0]) || '';
      if ($('#lit-gene')) $('#lit-gene').value = g;
      if ($('#lit-variant')) $('#lit-variant').value = v;
      if (g || v) runLiteratureSearch(g, v);
    });
  }
}

async function runLiteratureSearch(gene, variant, yearFrom = '', yearTo = '', sort = 'relevance') {
  switchInvTab('literature');
  const out = $('#lit-results');
  const btn = $('#lit-submit');
  if (!out) return;
  if (!gene && !variant) {
    out.innerHTML = `<div class="panel-body tiny" style="color:var(--err)">Please enter a gene symbol and/or variant identifier to search NCBI PubMed.</div>`;
    return;
  }
  if (btn) { btn.disabled = true; btn.textContent = 'Searching…'; }
  out.innerHTML = loadingHTML('Searching NCBI PubMed E-utilities and fetching publication abstracts…');

  try {
    const d = await api('/api/literature/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        gene: gene || null,
        variant: variant || null,
        year_from: yearFrom ? Number(yearFrom) : null,
        year_to: yearTo ? Number(yearTo) : null,
        sort: sort || 'relevance',
        limit: 15,
      }),
    });
    const arts = d.articles || [];
    const sc = d.counts_by_scope || {};
    out.innerHTML = `
      <div class="panel-body" style="border-top:1px solid var(--border-soft);background:var(--bg-2)">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">
          <div style="display:flex;gap:6px;flex-wrap:wrap" id="lit-tab-scopes">
            <button type="button" class="chip-btn active" data-lscope="all">All (${arts.length})</button>
            <button type="button" class="chip-btn" data-lscope="variant_direct">Direct Variant (${sc.variant_direct || 0})</button>
            <button type="button" class="chip-btn" data-lscope="gene_associated">Gene-Associated (${sc.gene_associated || 0})</button>
            <button type="button" class="chip-btn" data-lscope="general_background">General Background (${sc.general_background || 0})</button>
          </div>
          <div class="tiny muted">
            ${d.query_used ? `Query: <code>${esc(d.query_used)}</code> &middot; ` : ''}
            ${d.cached ? '<strong>SQLite cached</strong>' : '<strong>Live PubMed</strong>'}
            ${d.retrieved_at_utc ? ` (${esc(d.retrieved_at_utc)})` : ''}
          </div>
        </div>
        <div class="notice notice-info" style="margin:10px 0 0">${esc(d.disclaimer || 'Publication mention does not prove pathogenicity.')}</div>
      </div>
      ${d.error ? `<div class="panel-body tiny" style="color:var(--err)">${esc(d.error)}</div>` : ''}
      <div id="lit-tab-list">${renderLitListHTML(arts, d.note || 'No matching PubMed articles returned for these filters.')}</div>
    `;
    bindLitPinButtons(out, arts);
    $$('#lit-tab-scopes .chip-btn', out).forEach(b => b.addEventListener('click', () => {
      $$('#lit-tab-scopes .chip-btn', out).forEach(x => x.classList.remove('active'));
      b.classList.add('active');
      const target = b.dataset.lscope;
      $$('#lit-tab-list .lit-item', out).forEach(el => {
        el.hidden = target !== 'all' && el.dataset.scope !== target;
      });
    }));
  } catch (err) {
    out.innerHTML = `<div class="panel-body tiny" style="color:var(--err)">${esc(err.message)}</div>`;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = 'Search PubMed'; }
  }
}

function applyPresetFields(opts = {}) {
  const form = $('#inv-form');
  if (!form) return;

  if (opts.tab) switchInvTab(opts.tab);
  if (opts.variant) {
    const v = opts.variant;
    runSingleVariantInvestigation(v.chrom, v.pos, v.ref, v.alt, v.assembly || 'GRCh38', true);
    return;
  }

  if (opts.tab === 'literature') {
    if (opts.gene) $('#lit-gene').value = opts.gene;
    return;
  }

  form.reset();
  $('#inv-size').value = String(invState.pageSize || 25);
  if (opts.presetKey === 'high') {
    $('#inv-category').value = 'high';
    $('#inv-sort').value = 'score';
    $('#inv-order').value = 'desc';
  } else {
    if (opts.gene !== undefined) $('#inv-gene').value = opts.gene;
    if (opts.chrom !== undefined) $('#inv-chrom').value = opts.chrom;
    if (opts.posMin !== undefined) $('#inv-posmin').value = opts.posMin;
    if (opts.posMax !== undefined) $('#inv-posmax').value = opts.posMax;
    if (opts.category !== undefined) $('#inv-category').value = opts.category;
    if (opts.region !== undefined) $('#inv-region').value = opts.region;
    if (opts.clinsig !== undefined) $('#inv-clinsig').value = opts.clinsig;
    if (opts.sort) $('#inv-sort').value = opts.sort;
    if (opts.order) $('#inv-order').value = opts.order;
  }
  invState.page = 1;
}

function invQuery() {
  const p = new URLSearchParams();
  const val = id => ($(id).value || '').trim();
  if (val('#inv-gene')) p.set('gene', val('#inv-gene'));
  if (val('#inv-chrom')) p.set('chrom', val('#inv-chrom'));
  if (val('#inv-posmin')) p.set('pos_min', val('#inv-posmin'));
  if (val('#inv-posmax')) p.set('pos_max', val('#inv-posmax'));
  if (val('#inv-vtype')) p.set('vtype', val('#inv-vtype'));
  if (val('#inv-region')) p.set('region', val('#inv-region'));
  if (val('#inv-category')) p.set('category', val('#inv-category'));
  if (val('#inv-clinsig')) p.set('clinsig', val('#inv-clinsig'));
  if (val('#inv-csq')) p.set('consequence', val('#inv-csq'));
  if ($('#inv-hasclinvar').checked) p.set('has_clinvar', '1');
  if ($('#inv-hasvep').checked) p.set('has_vep', '1');
  p.set('sort', val('#inv-sort') || 'score');
  p.set('order', val('#inv-order') || 'desc');
  p.set('page', invState.page);
  p.set('page_size', invState.pageSize);
  return p.toString();
}

async function loadGeneDossierBanner(gene) {
  const banner = $('#gene-dossier-banner');
  if (!gene) { banner.hidden = true; banner.innerHTML = ''; return; }
  banner.hidden = false;
  banner.innerHTML = `<div class="panel"><div class="panel-body tiny muted">Loading gene dossier for ${esc(gene)}…</div></div>`;
  try {
    const d = await api('/api/gene/dossier?gene=' + encodeURIComponent(gene));
    const g = d.gene, t = d.totals;
    banner.innerHTML = `
      <div class="panel" style="margin-bottom:16px">
        <div class="panel-head row-between">
          <div>
            <h3>Gene Dossier: <span class="gene-name">${esc(g.gene_name || g.gene_id)}</span>
              <span class="gene-id">${esc(g.gene_id)}</span></h3>
            <p class="muted tiny">${esc(g.biotype)} &middot; chr${esc(g.chrom)}:${fmt(g.start)}&ndash;${fmt(g.end)} (${esc(g.strand)})</p>
          </div>
          <div class="head-actions">
            <a class="btn btn-sm" href="${esc(d.external_links.ensembl_gene)}" target="_blank" rel="noopener">Ensembl</a>
            <a class="btn btn-sm" href="${esc(d.external_links.clinvar_gene)}" target="_blank" rel="noopener">ClinVar</a>
            <a class="btn btn-sm" href="${esc(d.external_links.gnomad_gene)}" target="_blank" rel="noopener">gnomAD</a>
            <button type="button" class="btn btn-sm btn-primary" id="btn-gene-report">Build Gene Report</button>
          </div>
        </div>
        <div class="cards" style="padding:14px 18px">
          ${card('Catalogue Variants', fmt(t.variants_in_catalogue), `${fmt(d.by_region['Coding exon (CDS)'] || 0)} CDS`)}
          ${card('ClinVar Matched', fmt(t.clinvar_matched), 'exact allele records', 'c-del')}
          ${card('VEP Annotated', fmt(t.vep_annotated), 'local VEP subset', 'c-mnv')}
          ${card('High / Moderate', `${fmt(t.high_priority)} / ${fmt(t.moderate_priority)}`, 'research priority', 'c-prio')}
        </div>
      </div>`;
    $('#btn-gene-report').addEventListener('click', () => {
      localStorage.setItem('gp_report_gene_focus', g.gene_name || g.gene_id);
      location.hash = '#/reports';
    });
  } catch (_) {
    banner.hidden = true;
  }
}

async function loadInvestigationVariants() {
  const tbl = $('#inv-table');
  tbl.innerHTML = `<tbody><tr><td>${loadingHTML('Querying IndiGenomes & evidence databases…')}</td></tr></tbody>`;
  $('#inv-pager-top').innerHTML = '';
  $('#inv-pager-bottom').innerHTML = '';

  const gene = ($('#inv-gene').value || '').trim();
  loadGeneDossierBanner(gene);

  try {
    const d = await api('/api/investigate/variants?' + invQuery());
    $('#inv-count').textContent =
      `${d.total_is_exact ? '' : 'More than '}${fmt(d.total)} matching variant${d.total === 1 ? '' : 's'}`;

    if (!d.items.length) {
      tbl.innerHTML = `<tbody><tr><td>${emptyHTML(
        'No variants match these filters. Try widening the position range, switching priority category to All, or clearing a filter.')}</td></tr></tbody>`;
      return;
    }

    tbl.innerHTML = `
      <thead><tr>
        <th scope="col">Priority</th>
        <th scope="col" class="num">Score</th>
        <th scope="col">Position</th>
        <th scope="col">REF &gt; ALT</th>
        <th scope="col">Type</th>
        <th scope="col">Gene</th>
        <th scope="col">Region</th>
        <th scope="col">Consequence</th>
        <th scope="col">ClinVar</th>
        <th scope="col">Review</th>
        <th scope="col" class="num">Pin</th>
      </tr></thead>
      <tbody>${d.items.map((v, idx) => {
        const pinned = isPinned(v);
        return `<tr class="clickable" data-idx="${idx}" title="${esc(v.explanation || '')}">
          <td>${prioChip(v.priority_category)}</td>
          <td class="num">${scorePill(v.priority_score)}</td>
          <td class="mono">${esc(v.chrom)}:${fmt(v.pos)}</td>
          <td class="mono">${esc(v.ref.length > 10 ? v.ref.slice(0, 10) + '…' : v.ref)}&gt;${
                             esc(v.alt.length > 10 ? v.alt.slice(0, 10) + '…' : v.alt)}</td>
          <td><span class="badge ${esc(v.variant_type)}">${esc(v.variant_type)}</span></td>
          <td>${v.gene_name
                ? `<button type="button" class="link-btn inv-gene-link" data-gene="${esc(v.gene_name)}">${esc(v.gene_name)}</button>`
                : (v.gene_id ? `<span class="gene-id">${esc(v.gene_id)}</span>` : '<span class="muted">—</span>')}
              ${v.n_genes > 1 ? `<span class="muted tiny">+${v.n_genes - 1}</span>` : ''}</td>
          <td>${regionPill(v.region)}</td>
          <td>${v.vep && v.vep.most_severe_consequence
                ? `<span class="badge cls">${esc(v.vep.most_severe_consequence.replace(/_/g, ' '))}</span>`
                : '<span class="muted tiny">—</span>'}</td>
          <td style="white-space:normal">${v.clinvar ? sigChip(v.clinvar.clnsig) : '<span class="muted tiny">—</span>'}</td>
          <td>${v.clinvar ? starRating(v.clinvar.review_stars) : ''}</td>
          <td class="num"><button type="button" class="btn btn-sm btn-pin ${pinned ? 'pinned' : ''}" data-pin="${idx}" aria-label="Pin variant ${esc(v.id)}">${pinned ? 'Pinned' : '+ Pin'}</button></td>
        </tr>`;
      }).join('')}</tbody>`;

    $$('tbody tr.clickable', tbl).forEach(tr => tr.addEventListener('click', e => {
      if (e.target.closest('button')) return;
      const v = d.items[Number(tr.dataset.idx)];
      runSingleVariantInvestigation(v.chrom, v.pos, v.ref, v.alt, 'GRCh38', true);
    }));

    $$('.inv-gene-link', tbl).forEach(b => b.addEventListener('click', e => {
      e.stopPropagation();
      applyPresetFields({ gene: b.dataset.gene, category: '', sort: 'score', order: 'desc', presetKey: 'custom' });
      loadInvestigationVariants();
    }));

    $$('.btn-pin', tbl).forEach(b => b.addEventListener('click', e => {
      e.stopPropagation();
      const v = d.items[Number(b.dataset.pin)];
      const nowPinned = togglePin(v);
      b.classList.toggle('pinned', nowPinned);
      b.textContent = nowPinned ? 'Pinned' : '+ Pin';
    }));

    const pager = `
      <span class="pinfo">Page ${fmt(d.page)} of ${fmt(d.total_pages)}</span>
      <button type="button" class="btn" data-page="1" ${d.page === 1 ? 'disabled' : ''}>&laquo; First</button>
      <button type="button" class="btn" data-page="${d.page - 1}" ${d.page === 1 ? 'disabled' : ''}>Prev</button>
      <button type="button" class="btn" data-page="${d.page + 1}" ${d.page >= d.total_pages ? 'disabled' : ''}>Next</button>
      <button type="button" class="btn" data-page="${d.total_pages}" ${d.page >= d.total_pages ? 'disabled' : ''}>Last &raquo;</button>`;
    ['#inv-pager-top', '#inv-pager-bottom'].forEach(sel => {
      $(sel).innerHTML = pager;
      $$('button[data-page]', $(sel)).forEach(b => b.addEventListener('click', () => {
        invState.page = Math.max(1, parseInt(b.dataset.page, 10));
        loadInvestigationVariants();
      }));
    });
  } catch (err) {
    tbl.innerHTML = `<tbody><tr><td>${errorHTML(err.message)}</td></tr></tbody>`;
  }
}

async function pageInvestigate() {
  try {
    const list = await api('/api/chromosome-list');
    const sel = $('#inv-chrom');
    const mk = (items, label) => items.length
      ? `<optgroup label="${label}">${items.map(r =>
          `<option value="${esc(r.chrom)}">${esc(r.chrom)} (${fmt(r.records)})</option>`).join('')}</optgroup>`
      : '';
    sel.innerHTML = '<option value="">All chromosomes</option>'
      + mk(list.primary, 'Primary assembly')
      + mk(list.other.slice(0, 100), 'Other contigs');
    $('#qv-chrom-list').innerHTML = list.primary
      .map(r => `<option value="${esc(r.chrom)}">chr${esc(r.chrom)} (${fmt(r.records)} sites)</option>`).join('');
  } catch (err) { console.error('chrom list', err); }

  $$('.tab-btn[data-inv-tab]').forEach(b => b.addEventListener('click', () => {
    switchInvTab(b.dataset.invTab);
  }));

  $('#qv-form').addEventListener('submit', e => {
    e.preventDefault();
    runSingleVariantInvestigation(
      $('#qv-chrom').value,
      $('#qv-pos').value,
      $('#qv-ref').value,
      $('#qv-alt').value,
      $('#qv-assembly').value,
      $('#qv-ext').checked,
      $('#qv-refresh') ? $('#qv-refresh').checked : false
    );
  });

  $('#qv-clear').addEventListener('click', () => {
    $('#qv-form').reset();
    $('#qv-validation').hidden = true;
    $('#qv-result').innerHTML = '';
  });

  $$('.qv-ex').forEach(b => b.addEventListener('click', () =>
    runSingleVariantInvestigation(b.dataset.c, b.dataset.p, b.dataset.r, b.dataset.a, 'GRCh38', $('#qv-ext').checked, $('#qv-refresh') ? $('#qv-refresh').checked : false)));

  const litForm = $('#lit-form');
  if (litForm) {
    litForm.addEventListener('submit', e => {
      e.preventDefault();
      runLiteratureSearch(
        $('#lit-gene').value.trim(),
        $('#lit-variant').value.trim(),
        $('#lit-year-from').value.trim(),
        $('#lit-year-to').value.trim(),
        $('#lit-sort').value
      );
    });
    $('#lit-clear').addEventListener('click', () => {
      litForm.reset();
      $('#lit-results').innerHTML = `<div class="panel-body tiny muted">Enter a gene symbol or variant identifier above to search NCBI PubMed with full abstract retrieval.</div>`;
    });
    $$('.lit-ex').forEach(b => b.addEventListener('click', () => {
      $('#lit-gene').value = b.dataset.g || '';
      $('#lit-variant').value = b.dataset.v || '';
      runLiteratureSearch($('#lit-gene').value.trim(), $('#lit-variant').value.trim(), $('#lit-year-from').value.trim(), $('#lit-year-to').value.trim(), $('#lit-sort').value);
    }));
  }

  // Gene autocomplete
  let geneTimer = null;
  $('#inv-gene').addEventListener('input', () => {
    clearTimeout(geneTimer);
    const q = $('#inv-gene').value.trim();
    if (q.length < 2) return;
    geneTimer = setTimeout(async () => {
      try {
        const d = await api('/api/annotation/genes?limit=20&q=' + encodeURIComponent(q));
        $('#inv-gene-list').innerHTML = d.items.filter(g => g.gene_name)
          .map(g => `<option value="${esc(g.gene_name)}">${esc(g.biotype)}</option>`).join('');
      } catch (_) {}
    }, 200);
  });

  $('#inv-form').addEventListener('submit', e => {
    e.preventDefault();
    invState.page = 1;
    invState.pageSize = parseInt($('#inv-size').value, 10);
    loadInvestigationVariants();
  });

  $('#inv-reset').addEventListener('click', () => {
    applyPresetFields({ presetKey: 'high' });
    loadInvestigationVariants();
  });

  window.applyInvestigationPreset = opts => {
    applyPresetFields(opts);
    if (opts.tab === 'catalogue') {
      loadInvestigationVariants();
    }
  };

  if (invPresetState) {
    const initOpts = invPresetState;
    invPresetState = null;
    applyPresetFields(initOpts);
    if (initOpts.tab === 'catalogue') await loadInvestigationVariants();
  } else {
    switchInvTab('single');
    // Show an initial verified example without polluting user history
    runSingleVariantInvestigation('13', '32338167', 'C', 'G', 'GRCh38', true, false, false);
  }
}

/* =========================================================================
   VARIANT DETAIL DRAWER (with Live Ensembl VEP Enrichment)
   ========================================================================= */

let activeDrawerVariant = null;

function updateDrawerPinButton() {
  const btn = $('#drawer-pin');
  if (!btn || !activeDrawerVariant) return;
  const pinned = isPinned(activeDrawerVariant);
  btn.textContent = pinned ? 'Pinned in Report' : 'Pin to Report';
  btn.classList.toggle('pinned', pinned);
}

async function openExternalLiveVepModal(chrom, pos, ref, alt) {
  const back = $('#drawer-backdrop'), dr = $('#drawer');
  back.hidden = false; dr.hidden = false;
  $('#drawer-title').textContent = `${chrom}:${pos} ${ref}>${alt}`;
  activeDrawerVariant = null;
  $('#drawer-pin').hidden = true;
  $('#drawer-body').innerHTML = loadingHTML('Querying live Ensembl VEP REST API…');

  try {
    const live = await api('/api/investigate/live-vep', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chrom, pos, ref, alt }),
    });
    $('#drawer-body').innerHTML = `
      <div class="drawer-section">
        <div class="notice notice-warn" style="margin:0">
          <strong>Not in IndiGenomes catalogue.</strong> Live Ensembl VEP consequence retrieved externally.
        </div>
      </div>
      ${renderLiveVepResult(live)}`;
  } catch (err) {
    $('#drawer-body').innerHTML = errorHTML(err.message);
  }
}

function renderLiveVepResult(live) {
  const v = live.vep;
  const lp = live.live_priority;
  const p = v.predictions || {};
  return `
    <div class="drawer-section">
      <h4>Live Ensembl VEP Result ${evBadge('live external lookup')}</h4>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0 10px">
        ${prioChip(lp.category)} ${scorePill(lp.score)}
        <span class="rule-tag">${esc(lp.rule_id)}</span>
        <span class="muted tiny">${live.cached ? 'in-memory cached' : 'fetched live'}</span>
      </div>
      <p class="why">${esc(lp.explanation)}</p>
    </div>
    <div class="deflist">
      <div class="drow"><div class="dk">Consequence</div><div class="dv">${esc((v.most_severe_consequence || '—').replace(/_/g, ' '))}</div></div>
      <div class="drow"><div class="dk">Impact</div><div class="dv">${esc(v.impact || '—')}</div></div>
      <div class="drow"><div class="dk">Gene / Transcript</div><div class="dv mono">${esc(v.gene_symbol || '—')} · ${esc(v.transcript_id || '—')}</div></div>
      <div class="drow"><div class="dk">Amino acids / Codons</div><div class="dv mono">${esc(v.amino_acids || '—')} · ${esc(v.codons || '—')}</div></div>
      <div class="drow"><div class="dk">SIFT / PolyPhen-2</div><div class="dv">${esc((p.sift && p.sift.prediction) || '—')} / ${esc((p.polyphen && p.polyphen.prediction) || '—')}</div></div>
    </div>
    <div class="drawer-section"><p class="muted tiny">${esc(lp.note)}</p></div>`;
}

async function openDrawer(chrom, pos, ref, alt) {
  const back = $('#drawer-backdrop'), dr = $('#drawer');
  back.hidden = false; dr.hidden = false;
  $('#drawer-title').textContent = `${chrom}:${pos} ${ref}>${alt}`;
  $('#drawer-pin').hidden = false;
  $('#drawer-body').innerHTML = loadingHTML('Loading unified variant dossier…');

  try {
    const q = new URLSearchParams({ chrom, pos, ref, alt });
    const d = await api('/api/investigate/variant?' + q.toString());
    const p = d.present_in_dataset;
    const g = d.derived_in_this_pipeline;
    const pr = d.prioritisation;
    const a = d.annotation_from_external_databases;

    activeDrawerVariant = {
      id: p.id, chrom: p.chrom, pos: p.pos, ref: p.ref, alt: p.alt,
      gene_name: a && a.gene ? a.gene.gene_name : null,
      priority_category: pr && pr.priority ? pr.priority.category : null,
      priority_score: pr && pr.priority ? pr.priority.score : null,
    };
    updateDrawerPinButton();

    const dl = (pairs, blank = 'not reported') =>
      `<div class="deflist">${pairs.map(([k, v, mono]) =>
        `<div class="drow"><div class="dk">${esc(k)}</div>
         <div class="dv ${mono ? 'mono' : ''}">${
           v === null || v === undefined || v === '' ? `<span class="muted">${esc(blank)}</span>` : v
         }</div></div>`).join('')}</div>`;

    const linksHtml = Object.entries(d.external_links || {}).map(([k, url]) =>
      `<a class="btn btn-sm" href="${esc(url)}" target="_blank" rel="noopener">${esc(k.replace('_', ' ').toUpperCase())} &nearr;</a>`
    ).join('');

    $('#drawer-body').innerHTML = `
      <div class="ext-links">${linksHtml}</div>

      ${renderPriorityBlock(pr)}

      <div class="drawer-section"><h4>Source Record (IndiGenomes VCF)</h4></div>
      ${dl([
        ['Variant ID', esc(p.id), true],
        ['Locus', `${esc(p.chrom)}:${fmt(p.pos)}`, true],
        ['REF / ALT', `${esc(p.ref)} > ${esc(p.alt)}`, true],
        ['Type / ΔLength', `${esc(g.variant_type)} (${g.length_change > 0 ? '+' : ''}${g.length_change} bp)`],
        ['dbSNP VRT', `${esc(p.info_VRT)} (${esc(p.info_VRT_description)})`],
      ], 'not present in file')}

      ${renderDrawerAnnotation(a, p)}

      <div class="drawer-section"><h4>Nearby Catalogued Variants (&plusmn;1 kb)</h4></div>
      ${d.nearby_variants.length ? `<div class="table-wrap"><table class="data-table">
        <thead><tr><th scope="col" class="num">Position</th><th scope="col">REF&gt;ALT</th><th scope="col">Type</th><th scope="col" class="num">Distance</th></tr></thead>
        <tbody>${d.nearby_variants.map(n => `
          <tr class="clickable drawer-neighbour" data-chrom="${esc(n.chrom)}" data-pos="${n.pos}" data-ref="${esc(n.ref)}" data-alt="${esc(n.alt)}">
            <td class="num">${fmt(n.pos)}</td>
            <td class="mono">${esc(n.ref)}&gt;${esc(n.alt)}</td>
            <td><span class="badge ${esc(n.variant_type)}">${esc(n.variant_type)}</span></td>
            <td class="num muted">${n.distance > 0 ? '+' : ''}${fmt(n.distance)}</td>
          </tr>`).join('')}</tbody></table></div>`
        : emptyHTML('No other catalogued variant within 1 kb.')}`;

    $$('.drawer-neighbour', $('#drawer-body')).forEach(tr => tr.addEventListener('click', () =>
      openDrawer(tr.dataset.chrom, tr.dataset.pos, tr.dataset.ref, tr.dataset.alt)));

    const geneLink = $('#drawer-gene-jump');
    if (geneLink) {
      geneLink.addEventListener('click', () => {
        closeDrawer();
        goInvestigate({ tab: 'catalogue', gene: geneLink.dataset.gene, category: '', sort: 'score', order: 'desc', presetKey: 'custom' });
      });
    }

    const liveBtn = $('#btn-live-vep');
    if (liveBtn) {
      liveBtn.addEventListener('click', async () => {
        const host = $('#live-vep-slot');
        liveBtn.disabled = true;
        liveBtn.textContent = 'Querying Ensembl VEP…';
        try {
          const live = await api('/api/investigate/live-vep', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ chrom: p.chrom, pos: p.pos, ref: p.ref, alt: p.alt }),
          });
          host.innerHTML = renderLiveVepResult(live);
          liveBtn.remove();
        } catch (err) {
          host.innerHTML = `<div class="drawer-section">${errorHTML(err.message)}</div>`;
          liveBtn.disabled = false;
          liveBtn.textContent = 'Retry Live Ensembl VEP';
        }
      });
    }
  } catch (err) {
    $('#drawer-body').innerHTML = errorHTML(err.message);
  }
}

function renderPriorityBlock(pr) {
  if (!pr || !pr.priority) return '';
  const p = pr.priority;
  let html = `<div class="drawer-section">
    <h4>Research Priority &amp; Rule Reasoning</h4>
    <div style="display:flex;align-items:center;gap:8px;margin:6px 0 8px;flex-wrap:wrap">
      ${prioChip(p.category)} ${scorePill(p.score)}
      ${pr.rule ? `<span class="rule-tag">${esc(pr.rule.id)}</span>` : ''}
      <span class="muted tiny">${esc(p.evidence_tier)}</span>
    </div>
    ${pr.explanation ? `<p class="why">${esc(pr.explanation)}</p>` : ''}
  </div>`;

  if (p.score_components && p.score_components.length) {
    html += `<table class="score-table">
      ${p.score_components.map(c => `<tr>
        <td>${esc(c.factor)}</td>
        <td class="${c.contribution >= 0 ? 'pos' : 'neg'}">${c.contribution > 0 ? '+' : ''}${c.contribution}</td>
      </tr>`).join('')}
      <tr class="total"><td>Score Total</td><td>${p.score > 0 ? '+' : ''}${p.score}</td></tr>
    </table>`;
  }
  if (pr.reproduced_live) {
    html += `<div class="drawer-section"><p class="muted tiny">${
      pr.reproduced_live.matches_stored
        ? 'Traceability check passed: live re-evaluation matches stored prioritization.db.'
        : 'Warning: live rule evaluation differs from stored database.'
    }</p></div>`;
  }
  return html;
}

function renderDrawerAnnotation(a, p) {
  if (!a) return '';
  const dl = pairs => `<div class="deflist">${pairs.map(([k, v]) =>
    `<div class="drow"><div class="dk">${esc(k)}</div>
     <div class="dv">${v === null || v === undefined || v === '' ? '<span class="muted">not reported</span>' : v}</div></div>`).join('')}</div>`;

  let html = `<div class="drawer-section"><h4>Gene &amp; Region ${evBadge('positional annotation')}</h4></div>`;
  if (a.gene) {
    const g = a.gene;
    html += dl([
      ['Gene Symbol', g.gene_name
        ? `<button type="button" class="link-btn" id="drawer-gene-jump" data-gene="${esc(g.gene_name)}">${esc(g.gene_name)} (filter all)</button>`
        : '<span class="muted">unnamed</span>'],
      ['Ensembl Gene ID', `<span class="mono">${esc(g.gene_id)}</span>`],
      ['Biotype', esc(g.biotype)],
      ['Genomic Region', regionPill(a.region)],
      ['Overlapping Genes', esc(a.n_overlapping_genes)],
    ]);
  } else {
    html += dl([['Genomic Region', regionPill(a.region || 'Unannotated')]]);
  }

  html += `<div class="drawer-section"><h4>ClinVar Assertions ${evBadge('database-reported assertion')}</h4></div>`;
  if (a.clinvar) {
    const c = a.clinvar;
    html += dl([
      ['Significance', sigChip(c.clinical_significance)],
      ['Review Status', `${starRating(c.review_stars)} <span class="muted tiny">${esc(c.review_status || '')}</span>`],
      ['Conditions', esc(c.conditions || 'not specified')],
      ['Variation ID', c.variation_id ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.variation_id)}</a>` : null],
    ]);
  } else {
    html += `<div class="drawer-section"><p class="muted tiny">No ClinVar record for this exact allele (absence is not evidence of benignity).</p></div>`;
  }

  html += `<div class="drawer-section row-between">
    <h4>Ensembl VEP ${evBadge('computational annotation')}</h4>
    ${!a.vep ? `<button type="button" class="btn btn-sm btn-primary" id="btn-live-vep">Query Live Ensembl VEP</button>` : ''}
  </div>`;
  if (a.vep) {
    const v = a.vep, pr = v.predictions || {};
    html += dl([
      ['Most Severe Consequence', esc((v.most_severe_consequence || '').replace(/_/g, ' '))],
      ['Impact', esc(v.impact)],
      ['Transcript', `<span class="mono">${esc(v.transcript_id || '')}</span>${v.canonical_transcript ? ' (canonical)' : ''}`],
      ['Amino Acids / Codons', `<span class="mono">${esc(v.amino_acids || '—')} · ${esc(v.codons || '—')}</span>`],
      ['SIFT', pr.sift && pr.sift.prediction ? `${esc(pr.sift.prediction)} (${pr.sift.score ?? '—'})` : null],
      ['PolyPhen-2', pr.polyphen && pr.polyphen.prediction ? `${esc(pr.polyphen.prediction)} (${pr.polyphen.score ?? '—'})` : null],
    ]);
  } else {
    html += `<div id="live-vep-slot"><div class="drawer-section"><p class="muted tiny">Not in precomputed 9,766-variant VEP subset. Click <strong>Query Live Ensembl VEP</strong> above to retrieve transcript consequences and compute a live priority score on demand.</p></div></div>`;
  }
  return html;
}

function closeDrawer() {
  $('#drawer-backdrop').hidden = true;
  $('#drawer').hidden = true;
}

/* =========================================================================
   3. PAGE: EVIDENCE ANALYSIS (merges Annotation Overview + Tier/Quality)
   ========================================================================= */

async function pageEvidence() {
  const host = $('#evidence-body');
  host.innerHTML = loadingHTML('Loading evidence analysis…');
  try {
    const d = await api('/api/evidence/summary');
    const gene = d.gene_stage, cv = d.clinvar_stage, vep = d.vep_stage;
    const total = d.catalogue.total_records;
    const matched = cv.matching.indigenomes_variants_matched;
    const vepN = d.priority_summary.counts.vep_records_available;
    const top = (counts, n) => Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, n);
    const topVep = vep ? top(vep.most_severe_consequence_distribution, 10) : [];

    host.innerHTML = `
      <div class="cards">
        <div class="card"><div class="k">Annotated variants</div><div class="v">${fmt(gene.counts.variants_annotated)}</div>
          <div class="s">${pct(gene.counts.variants_annotated, total)} of the catalogue, Ensembl ${esc(d.meta.ensembl_release || '116')}</div></div>
        <div class="card"><div class="k">ClinVar matches</div><div class="v">${fmt(matched)}</div>
          <div class="s">${pct(matched, total)} of the catalogue, ${esc(d.meta.clinvar_file_date || '')}</div></div>
        <div class="card"><div class="k">VEP-covered variants</div><div class="v">${fmt(vepN)}</div>
          <div class="s">${pct(vepN, total)} of the catalogue</div></div>
      </div>

      ${topVep.length ? `<div class="panel">
        <div class="panel-head"><h3>Top 10 VEP Consequences</h3>
          <p class="muted tiny">Most severe consequence per variant, VEP-covered variants only</p></div>
        <div class="chart-wrap tall"><canvas id="chart-vep" role="img" aria-label="Bar chart of the ten most common VEP consequences"></canvas></div>
      </div>` : ''}

      <div class="grid-2">
        <div class="panel">
          <div class="panel-head"><h3>ClinVar Significance</h3>
            <p class="muted tiny">Six largest classes</p></div>
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Significance</th><th scope="col" class="num">Variants</th><th scope="col" class="num">Share</th></tr></thead>
            <tbody>${top(cv.clinical_significance_distribution, 6).map(([k, v]) => `<tr>
              <td>${sigChip(k)}</td><td class="num">${fmt(v)}</td><td class="num muted">${pct(v, matched)}</td>
            </tr>`).join('')}</tbody>
          </table></div>
        </div>
        <div class="panel">
          <div class="panel-head"><h3>ClinVar Review Stars</h3>
            <p class="muted tiny">More stars mean stronger review</p></div>
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th scope="col">Stars</th><th scope="col">Meaning</th><th scope="col" class="num">Variants</th></tr></thead>
            <tbody>${Object.entries(cv.review_status_distribution).map(([k, v]) => `<tr>
              <td>${k === 'unmapped' ? '<span class="muted">None given</span>' : starRating(parseInt(k, 10))}</td>
              <td class="muted" style="white-space:normal">${esc(cv.review_star_meaning[k] || '—')}</td><td class="num">${fmt(v)}</td>
            </tr>`).join('')}</tbody>
          </table></div>
        </div>
      </div>`;

    drawChart('chart-vep', c => barConfig(c, {
      labels: topVep.map(([k]) => k.replace(/_/g, ' ')), horizontal: true,
      series: [{ label: 'Variants', values: topVep.map(([, v]) => v), color: '--accent' }],
      endLabel: i => fmt(topVep[i][1]),
    }));
  } catch (err) {
    host.innerHTML = errorHTML(err.message);
  }
}

/* =========================================================================
   5. PAGE: RESEARCH REPORTS
   ========================================================================= */

let lastBuiltReport = null;

function downloadFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function renderReportsWorkspace() {
  const host = $('#reports-body');
  const actions = $('#report-export-actions');
  if (!host) return;

  const pinned = getPinned();
  const pinnedLit = getPinnedLit();
  const notes = getNotes();
  const prefillGene = localStorage.getItem('gp_report_gene_focus') || '';
  if (prefillGene) localStorage.removeItem('gp_report_gene_focus');

  actions.innerHTML = `
    <button type="button" class="btn" id="rep-dl-md" ${lastBuiltReport ? '' : 'disabled'}>Download Markdown (.md)</button>
    <button type="button" class="btn" id="rep-dl-csv" ${lastBuiltReport ? '' : 'disabled'}>Download CSV</button>
    <button type="button" class="btn" id="rep-dl-json" ${lastBuiltReport ? '' : 'disabled'}>Download JSON</button>
    <button type="button" class="btn btn-primary" id="rep-print">Print / Save PDF</button>
  `;

  host.innerHTML = `
    <div class="panel no-print">
      <div class="panel-head row-between">
        <div>
          <h3>Study Metadata &amp; Report Scope</h3>
          <p class="muted tiny">Include pinned workspace variants, pinned PubMed citations, or generate a gene-level evidence dossier</p>
        </div>
        <div style="display:flex;gap:8px">
          ${pinned.length ? `<button type="button" class="btn btn-sm" id="rep-clear-pins">Clear ${pinned.length} variant(s)</button>` : ''}
          ${pinnedLit.length ? `<button type="button" class="btn btn-sm" id="rep-clear-lit">Clear ${pinnedLit.length} paper(s)</button>` : ''}
        </div>
      </div>
      <form class="filters" id="rep-form" style="border:none;border-radius:0">
        <label for="rep-title" style="flex:1 1 240px">Report title
          <input type="text" id="rep-title" value="${prefillGene ? `IndiGenomes Evidence Dossier: ${esc(prefillGene)}` : 'IndiGenomes Variant Investigation Report'}">
        </label>
        <label for="rep-inv">Investigator
          <input type="text" id="rep-inv" value="Research Analyst">
        </label>
        <label for="rep-gene">Target gene (optional if pins exist)
          <input type="text" id="rep-gene" value="${esc(prefillGene)}" placeholder="e.g. BRCA2">
        </label>
        <label for="rep-hyp" style="flex-basis:100%">Research objective / hypothesis
          <textarea id="rep-hyp" rows="2" placeholder="Describe the investigation scope, inclusion criteria, or follow-up question…"></textarea>
        </label>
        <div class="filter-actions">
          <button type="submit" class="btn btn-primary">Compile Report Preview</button>
        </div>
      </form>
    </div>

    <div class="panel no-print">
      <div class="panel-head row-between">
        <h3>Pinned Variants in Workspace (${pinned.length})</h3>
        <a href="#/investigate" class="tiny">+ Add variants from Investigation &rarr;</a>
      </div>
      ${pinned.length ? `<div class="table-wrap"><table class="data-table">
        <thead><tr>
          <th scope="col">Variant</th><th scope="col">Gene</th><th scope="col">Priority</th>
          <th scope="col">Investigator Note</th><th scope="col" class="num">Remove</th>
        </tr></thead>
        <tbody>${pinned.map((v, idx) => {
          const k = variantKey(v);
          return `<tr>
            <td class="mono"><button type="button" class="link-btn rep-open-v" data-idx="${idx}">${esc(v.id)}</button></td>
            <td>${esc(v.gene_name || '—')}</td>
            <td>${prioChip(v.priority_category)} ${scorePill(v.priority_score)}</td>
            <td style="min-width:220px"><input type="text" class="rep-note-input" data-key="${esc(k)}" value="${esc(notes[k] || '')}" placeholder="Add curation note…" style="width:100%"></td>
            <td class="num"><button type="button" class="btn btn-sm rep-rm-v" data-idx="${idx}">Remove</button></td>
          </tr>`;
        }).join('')}</tbody>
      </table></div>` : emptyHTML('No variants pinned yet. Use "+ Pin" in Variant Investigation or enter a Target Gene above to compile a report.')}
    </div>

    <div class="panel no-print">
      <div class="panel-head row-between">
        <h3>Pinned Scientific Literature (${pinnedLit.length})</h3>
        <button type="button" class="link-btn" id="rep-go-lit">+ Discover PubMed literature &rarr;</button>
      </div>
      ${pinnedLit.length ? `<div class="table-wrap"><table class="data-table">
        <thead><tr>
          <th scope="col">Publication Title</th><th scope="col">Scope</th><th scope="col">Journal / Year</th><th scope="col" class="num">Remove</th>
        </tr></thead>
        <tbody>${pinnedLit.map((art, idx) => `<tr>
          <td style="white-space:normal"><a href="${esc(art.url)}" target="_blank" rel="noopener">${esc(art.title)} &nearr;</a> <span class="badge">PMID ${esc(art.pmid)}</span></td>
          <td>${scopeBadge(art.evidence_scope, art.evidence_scope_label)}</td>
          <td class="tiny muted">${esc(art.journal || '')} ${art.pubyear ? `(${esc(String(art.pubyear))})` : ''}</td>
          <td class="num"><button type="button" class="btn btn-sm rep-rm-lit" data-idx="${idx}">Remove</button></td>
        </tr>`).join('')}</tbody>
      </table></div>` : emptyHTML('No PubMed articles pinned yet. Use "+ Add to Report" inside Variant Investigation or the PubMed Literature tab.')}
    </div>

    <div class="panel" id="rep-preview-panel">
      <div class="panel-head"><h3>Report Preview</h3></div>
      <div id="rep-preview" class="report-preview">
        <p class="muted tiny">Click <strong>Compile Report Preview</strong> above to assemble live evidence, rule explanations, literature citations, and provenance for export.</p>
      </div>
    </div>`;

  $$('.rep-note-input', host).forEach(inp => inp.addEventListener('input', () => {
    const cur = getNotes();
    cur[inp.dataset.key] = inp.value;
    saveNotes(cur);
  }));
  $$('.rep-open-v', host).forEach(b => b.addEventListener('click', () => {
    const v = pinned[Number(b.dataset.idx)];
    openDrawer(v.chrom, v.pos, v.ref, v.alt);
  }));
  $$('.rep-rm-v', host).forEach(b => b.addEventListener('click', () => {
    const v = pinned[Number(b.dataset.idx)];
    togglePin(v);
  }));
  $$('.rep-rm-lit', host).forEach(b => b.addEventListener('click', () => {
    const a = pinnedLit[Number(b.dataset.idx)];
    togglePinLit(a);
  }));
  const goLitBtn = $('#rep-go-lit');
  if (goLitBtn) goLitBtn.addEventListener('click', () => goInvestigate({ tab: 'literature', gene: ($('#rep-gene').value || '').trim() }));
  const clrBtn = $('#rep-clear-pins');
  if (clrBtn) clrBtn.addEventListener('click', () => { savePinned([]); renderReportsWorkspace(); });
  const clrLitBtn = $('#rep-clear-lit');
  if (clrLitBtn) clrLitBtn.addEventListener('click', () => { savePinnedLit([]); renderReportsWorkspace(); });

  $('#rep-print').addEventListener('click', () => window.print());
  $('#rep-dl-md').addEventListener('click', () => {
    if (lastBuiltReport) downloadFile('genomepredict_report.md', lastBuiltReport.markdown, 'text/markdown;charset=utf-8');
  });
  $('#rep-dl-json').addEventListener('click', () => {
    if (lastBuiltReport) downloadFile('genomepredict_report.json', JSON.stringify(lastBuiltReport, null, 2), 'application/json');
  });
  $('#rep-dl-csv').addEventListener('click', () => {
    if (!lastBuiltReport) return;
    const hdr = ['id', 'chrom', 'pos', 'ref', 'alt', 'gene', 'region', 'priority_category', 'priority_score', 'rule_id', 'clinvar', 'vep_consequence', 'note'];
    const csvRows = [hdr.join(',')].concat(lastBuiltReport.variants.map(v => [
      v.id, v.chrom, v.pos, v.ref, v.alt, v.gene_name || '', v.region || '',
      v.priority_category || '', v.priority_score ?? '', v.rule_id || '',
      v.clinvar ? (v.clinvar.clnsig || '') : '',
      v.vep ? (v.vep.most_severe_consequence || '') : '',
      v.researcher_note || '',
    ].map(x => `"${String(x).replace(/"/g, '""')}"`).join(',')));
    downloadFile('genomepredict_report.csv', csvRows.join('\n'), 'text/csv;charset=utf-8');
  });

  async function buildPreview() {
    const prev = $('#rep-preview');
    prev.innerHTML = loadingHTML('Compiling evidence, citations, and provenance…');
    try {
      const data = await api('/api/report/build', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: $('#rep-title').value,
          investigator: $('#rep-inv').value,
          hypothesis: $('#rep-hyp').value,
          gene: ($('#rep-gene').value || '').trim() || null,
          variants: getPinned(),
          notes: getNotes(),
          literature: getPinnedLit(),
        }),
      });
      lastBuiltReport = data;
      recordReportHistory({
        kind: 'Research Dossier',
        title: data.title,
        variant_count: data.variant_count,
        literature_count: data.literature_count || 0,
        generated_at_utc: data.generated_at_utc,
      });
      $('#rep-dl-md').disabled = false;
      $('#rep-dl-csv').disabled = false;
      $('#rep-dl-json').disabled = false;

      const litItems = data.literature || [];
      prev.innerHTML = `
        <h2>${esc(data.title)}</h2>
        <p class="tiny muted">Generated ${esc(data.generated_at_utc)} &middot; Investigator: ${esc(data.investigator)} &middot; Source: IndiGenomes GRCh38 (18,016,257 sites)</p>
        ${data.hypothesis ? `<div class="notice notice-info" style="margin:12px 0"><strong>Objective:</strong> ${esc(data.hypothesis)}</div>` : ''}
        <h3>Variant Evidence Summary (${data.variant_count})</h3>
        ${data.variants.length ? `<div class="table-wrap"><table class="data-table">
          <thead><tr>
            <th scope="col">Variant</th><th scope="col">Gene</th><th scope="col">Region</th>
            <th scope="col">Priority</th><th scope="col" class="num">Score</th><th scope="col">ClinVar</th><th scope="col">VEP</th><th scope="col">Note</th>
          </tr></thead>
          <tbody>${data.variants.map(v => `<tr>
            <td class="mono">${esc(v.id)}</td>
            <td>${esc(v.gene_name || '—')}</td>
            <td>${esc(v.region || '—')}</td>
            <td>${prioChip(v.priority_category)}</td>
            <td class="num">${scorePill(v.priority_score)}</td>
            <td>${v.clinvar ? esc(v.clinvar.clnsig) : '—'}</td>
            <td>${v.vep ? esc(v.vep.most_severe_consequence) : '—'}</td>
            <td style="white-space:normal">${esc(v.researcher_note || '—')}</td>
          </tr>`).join('')}</tbody>
        </table></div>` : emptyHTML('No variants matched this report scope.')}
        ${litItems.length ? `
          <h3>Scientific Literature Citations (${litItems.length})</h3>
          <p class="tiny muted" style="margin-bottom:8px">Mention of a gene or variant in a publication does not constitute proof of pathogenicity.</p>
          <ul class="bullets">${litItems.map(a => `<li>
            <a href="${esc(a.url)}" target="_blank" rel="noopener"><strong>${esc(a.title)}</strong> &nearr;</a>
            (PMID ${esc(a.pmid)}) &mdash; ${esc(a.first_author ? a.first_author + ' et al., ' : '')}${esc(a.journal || '')} ${a.pubyear ? `(${esc(String(a.pubyear))})` : ''}
            ${scopeBadge(a.evidence_scope, a.evidence_scope_label)}
            ${a.abstract ? `<div class="tiny muted" style="margin-top:3px">${esc(a.abstract.slice(0, 260))}${a.abstract.length > 260 ? '…' : ''}</div>` : ''}
          </li>`).join('')}</ul>
        ` : ''}`;
    } catch (err) {
      prev.innerHTML = errorHTML(err.message);
    }
  }

  $('#rep-form').addEventListener('submit', e => { e.preventDefault(); buildPreview(); });
  if (prefillGene || pinned.length || pinnedLit.length) buildPreview();
}

/* =========================================================================
   5b. PAGE: MACHINE LEARNING MODEL
   Reads the saved experiment record (/api/ml/results) and lets the user
   score a feature combination with the saved model (/api/ml/inspect).
   ========================================================================= */

const ML_MODEL_NAMES = {
  majority_baseline: 'Majority-class baseline',
  one_rule_vep_impact: 'One-rule baseline (VEP impact = HIGH)',
  logistic_regression: 'Logistic regression',
  random_forest: 'Random forest',
  gradient_boosting: 'Gradient boosting',
  decision_tree: 'Decision tree',
  svm_rbf: 'SVM (RBF kernel)',
};
const ML_PRIMARY_SET = 'Context + VEP consequence';
const ML_FEATURES_PRIMARY = [
  'variant_type', 'region_label', 'gene_biotype', 'indel_frame',
  'vep_consequence', 'vep_impact', 'abs_length_change', 'n_genes',
];

function mlNum(x, d = 3) {
  return (x === null || x === undefined || Number.isNaN(x)) ? '—' : Number(x).toFixed(d);
}

function mlConfusionHTML(cm) {
  if (!cm) return emptyHTML('Confusion matrix not available.');
  // Shade by share of the row: the classes are very uneven, so raw counts
  // would leave the whole pathogenic row looking empty.
  const cell = (n, rowTotal, actual) => {
    const share = rowTotal ? n / rowTotal : 0;
    return `<td style="--shade:${(share * 45).toFixed(1)}%"><b>${fmt(n)}</b><span>${(share * 100).toFixed(1)}% of ${actual}</span></td>`;
  };
  const benign = cm.tn + cm.fp, path = cm.fn + cm.tp;
  return `
    <table class="cm-grid">
      <thead><tr><td></td><th scope="col">Predicted benign</th><th scope="col">Predicted pathogenic</th></tr></thead>
      <tbody>
        <tr><th scope="row">Actual benign</th>${cell(cm.tn, benign, 'benign')}${cell(cm.fp, benign, 'benign')}</tr>
        <tr><th scope="row">Actual pathogenic</th>${cell(cm.fn, path, 'pathogenic')}${cell(cm.tp, path, 'pathogenic')}</tr>
      </tbody>
    </table>`;
}

async function pageML() {
  const host = $('#ml-body');
  host.innerHTML = loadingHTML('Loading model results…');

  let r;
  try {
    r = await api('/api/ml/results');
  } catch (err) {
    host.innerHTML = errorHTML(err.message + ' (run: python src/ml/experiment.py)');
    return;
  }

  const ds = r.dataset || {}, sp = r.split || {};
  const rows = (r.comparison || []).filter(c =>
    c.feature_set === ML_PRIMARY_SET || c.model === 'majority_baseline' || c.model === 'one_rule_vep_impact');
  const learned = rows.filter(c => r.models && r.models.context_plus_consequence && r.models.context_plus_consequence[c.model]);
  const best = learned.slice().sort((a, b) => b.pr_auc - a.pr_auc)[0] || {};
  const saved = (r.models && r.models.context_plus_consequence && r.models.context_plus_consequence.logistic_regression) || {};
  const savedTest = saved.test_at_tuned_threshold || {};
  const ho = r.held_out_chromosome_check || {};

  host.innerHTML = `
    <div class="cards">
      <div class="card"><div class="k">Labelled variants</div><div class="v">${fmt(ds.n_variants)}</div>
        <div class="s">${fmt(ds.pathogenic)} pathogenic · ${fmt(ds.benign)} benign</div></div>
      <div class="card"><div class="k">Train / test split</div><div class="v">${fmt(sp.train_n)} / ${fmt(sp.test_n)}</div>
        <div class="s">Grouped by gene, ${fmt(sp.genes_shared_between_train_and_test)} genes shared</div></div>
      <div class="card"><div class="k">Best ROC-AUC (test)</div><div class="v">${mlNum(Math.max(...learned.map(c => c.roc_auc)))}</div>
        <div class="s">${esc(ML_MODEL_NAMES[best.model] || '')}</div></div>
      <div class="card"><div class="k">Best PR-AUC (test)</div><div class="v">${mlNum(best.pr_auc)}</div>
        <div class="s">Baseline rule: ${mlNum(r.verdict && r.verdict.one_rule_pr_auc)}</div></div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Task</h3></div>
      <div class="deflist">
        <div class="drow"><div class="dk">Goal</div><div class="dv">Classify a variant as ClinVar <b>pathogenic</b> or <b>benign</b> from its genomic features</div></div>
        <div class="drow"><div class="dk">Labels</div><div class="dv">NCBI ClinVar clinical significance (pathogenic / likely pathogenic vs benign / likely benign)</div></div>
        <div class="drow"><div class="dk">Input features</div><div class="dv mono">${ML_FEATURES_PRIMARY.join(', ')}</div></div>
        <div class="drow"><div class="dk">Validation</div><div class="dv">${esc(sp.strategy || '')} (${fmt(sp.n_splits)} folds); decision threshold tuned on training folds only</div></div>
        <div class="drow"><div class="dk">Saved model</div><div class="dv">Logistic regression (<span class="mono">${esc((r.artifacts && r.artifacts.model_file) || '')}</span>)</div></div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Model comparison (held-out test set, ${fmt(sp.test_n)} variants)</h3></div>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Model</th><th class="num">Accuracy</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">F1</th><th class="num">ROC-AUC</th><th class="num">PR-AUC</th></tr></thead>
        <tbody>${rows.map(c => `
          <tr class="${c.model === best.model ? 'row-best' : ''}">
            <td>${esc(ML_MODEL_NAMES[c.model] || c.model)}${c.model === best.model ? ' <span class="badge cls">best</span>' : ''}</td>
            <td class="num">${mlNum(c.accuracy)}</td><td class="num">${mlNum(c.precision)}</td>
            <td class="num">${mlNum(c.recall)}</td><td class="num">${mlNum(c.f1)}</td>
            <td class="num">${mlNum(c.roc_auc)}</td><td class="num">${mlNum(c.pr_auc)}</td>
          </tr>`).join('')}
        </tbody></table></div>
      <div class="chart-wrap tall"><canvas id="chart-ml" role="img" aria-label="Bar chart comparing ROC-AUC and PR-AUC for each model in the table above"></canvas></div>
      <div class="panel-foot tiny muted">Best learned model: ${esc(ML_MODEL_NAMES[best.model] || '')} (PR-AUC ${mlNum(best.pr_auc)}), ${mlNum(best.pr_auc - ((r.verdict && r.verdict.one_rule_pr_auc) || 0), 3)} above the single-rule baseline. VEP impact is the strongest predictor.</div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-head"><h3>Confusion matrix — saved model</h3>
          <p class="muted tiny">Logistic regression, test set, threshold ${mlNum(saved.tuned_threshold, 2)}</p></div>
        ${mlConfusionHTML(savedTest.confusion_matrix)}
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Generalisation check</h3>
          <p class="muted tiny">Trained on chromosomes 3–X, tested on chromosomes ${esc((ho.held_out_chromosomes || []).join(', '))}</p></div>
        <div class="deflist">
          <div class="drow"><div class="dk">Test variants</div><div class="dv">${fmt(ho.test_n)} (${fmt(ho.positives)} pathogenic)</div></div>
          <div class="drow"><div class="dk">ROC-AUC</div><div class="dv mono">${mlNum(ho.roc_auc)}</div></div>
          <div class="drow"><div class="dk">PR-AUC</div><div class="dv mono">${mlNum(ho.pr_auc)}</div></div>
          <div class="drow"><div class="dk">Recall</div><div class="dv mono">${mlNum(ho.recall)}</div></div>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><h3>Try the model</h3>
        <p class="muted tiny">Score a combination of variant features with the saved model</p></div>
      <form class="filters" id="ml-form" style="border:none;border-radius:0">
        <label>Variant type
          <select name="variant_type"><option>SNV</option><option>Insertion</option><option>Deletion</option><option>MNV</option></select></label>
        <label>Region
          <select name="region_label"><option>Coding exon</option><option>Exonic UTR/non-coding</option><option>Intronic</option><option>Intergenic</option></select></label>
        <label>VEP consequence
          <select name="vep_consequence">
            <option>missense_variant</option><option>stop_gained</option><option>frameshift_variant</option>
            <option>splice_donor_variant</option><option>splice_acceptor_variant</option><option>start_lost</option>
            <option>inframe_deletion</option><option>inframe_insertion</option><option>synonymous_variant</option>
            <option>intron_variant</option><option>3_prime_UTR_variant</option><option>5_prime_UTR_variant</option>
          </select></label>
        <label>VEP impact
          <select name="vep_impact"><option>HIGH</option><option selected>MODERATE</option><option>LOW</option><option>MODIFIER</option></select></label>
        <label>Length change
          <input type="number" name="abs_length_change" value="0" min="0" step="1"></label>
        <div class="filter-actions"><button type="submit" class="btn btn-primary">Predict</button></div>
      </form>
      <div id="ml-result"></div>
    </div>`;

  drawChart('chart-ml', c => barConfig(c, {
    labels: rows.map(m => ML_MODEL_NAMES[m.model] || m.model), horizontal: true, max: 1, format: v => mlNum(v),
    series: [
      { label: 'ROC-AUC', values: rows.map(m => m.roc_auc), color: '--accent' },
      { label: 'PR-AUC', values: rows.map(m => m.pr_auc), color: '--chart-2' },
    ],
  }));

  const form = $('#ml-form');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const f = new FormData(form);
    const vt = f.get('variant_type');
    const len = parseInt(f.get('abs_length_change'), 10) || 0;
    const frame = (vt === 'SNV' || vt === 'MNV') ? 'not_an_indel' : (len % 3 !== 0 ? 'frame_shifting' : 'in_frame');
    const q = new URLSearchParams({
      variant_type: vt, region_label: f.get('region_label'), gene_biotype: 'protein_coding',
      indel_frame: frame, vep_consequence: f.get('vep_consequence'), vep_impact: f.get('vep_impact'),
      abs_length_change: String(len), n_genes: '1',
    });
    const out = $('#ml-result');
    out.innerHTML = loadingHTML('Scoring…');
    try {
      const [d, cutoff] = await Promise.all([api('/api/ml/inspect?' + q.toString()), mlThreshold()]);
      const p = d.model_probability_pathogenic_label;
      out.innerHTML = `
        <div class="deflist">
          <div class="drow"><div class="dk">Model score</div><div class="dv mono"><b>${mlNum(p, 3)}</b></div></div>
          <div class="drow"><div class="dk">Model prediction</div><div class="dv">${p >= cutoff ? 'pathogenic' : 'benign'} <span class="muted tiny">(pathogenic at ${mlNum(cutoff, 2)} or above)</span></div></div>
          <div class="drow"><div class="dk">Baseline rule says</div><div class="dv">${esc(d.one_rule_says)}</div></div>
        </div>`;
    } catch (err) {
      out.innerHTML = errorHTML(err.message);
    }
  });
}

/* =========================================================================
   6. PAGE: ABOUT AND METHODOLOGY (merges Dataset Overview + Methodology)
   ========================================================================= */

async function pageAbout() {
  const host = $('#about-body');
  host.innerHTML = loadingHTML('Loading dataset & methodology…');

  try {
    const [d, v] = await Promise.all([
      api('/api/dataset'),
      api('/api/variant-types'),
    ]);
    const h = d.vcf_header, c = d.counts;
    const rows = pairs => `<div class="deflist">${pairs.map(([k, val, mono]) =>
      `<div class="drow"><div class="dk">${esc(k)}</div><div class="dv ${mono ? 'mono' : ''}">${val}</div></div>`
    ).join('')}</div>`;

    host.innerHTML = `
      <div class="panel">
        <div class="panel-head"><h3>Dataset Provenance &amp; Structure</h3>
          <p class="muted tiny">Read directly from the IndiGenomes VCF header</p></div>
        ${rows([
          ['Resource', esc(d.source.resource)],
          ['File name', esc(d.source.file_name) + ' (' + esc(bytes(d.source.file_size_bytes)) + ')', true],
          ['Official portal', `<a href="${esc(d.source.resource_url)}" target="_blank" rel="noopener">${esc(d.source.resource_url)}</a>`],
          ['Publication', `<a href="https://doi.org/${esc(d.source.publication_doi)}" target="_blank" rel="noopener">doi:${esc(d.source.publication_doi)}</a>`],
          ['VCF version / Reference', `${esc(h.fileformat)} &middot; ${esc(h.reference)} (${esc(d.genome_assembly.assembly)})`, true],
          ['Total records / Contigs', `${fmt(c.total_records)} records across ${fmt(c.distinct_contigs)} contigs (${fmt(c.records_on_primary_chromosomes)} primary)`],
          ['Ti/Tv ratio', esc(v.snv_detail.ti_tv_ratio)],
        ])}
      </div>

      <div class="panel">
        <div class="panel-head"><h3>Pipeline Overview</h3></div>
        <div class="flow">
          <div class="flow-box"><b>IndiGenomes VCF</b><span>18 million sites</span></div>
          <span class="flow-arrow" aria-hidden="true">&rarr;</span>
          <div class="flow-box"><b>VCF processing</b><span>variants.db</span></div>
          <span class="flow-arrow" aria-hidden="true">&rarr;</span>
          <div class="flow-box"><b>Annotation</b><span>Ensembl GTF, ClinVar, VEP</span></div>
          <span class="flow-arrow" aria-hidden="true">&rarr;</span>
          <div class="flow-split">
            <div class="flow-box"><b>Rule-based prioritisation</b><span>priority and score</span></div>
            <div class="flow-box"><b>ML classifier</b><span>pathogenic or benign</span></div>
          </div>
          <span class="flow-arrow" aria-hidden="true">&rarr;</span>
          <div class="flow-box"><b>Web app and reports</b><span>search, evidence, PDF</span></div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head"><h3>Processing, Annotation &amp; Prioritisation Methodology</h3></div>
        <ol class="steps">
          <li><b>Streaming VCF Ingestion (<code>src/data_processing/process_vcf.py</code>)</b>
            Streams the 18,016,257 IndiGenomes records in constant memory, classifies alleles by REF/ALT shape (verified against dbSNP VRT codes), and builds indexed SQLite storage (<code>variants.db</code>).</li>
          <li><b>Offline Reference Annotation (<code>src/annotation/</code>)</b>
            Assigns Ensembl GTF release 116 gene/exon/CDS intervals across all 17,125,998 primary-assembly variants, matches exact alleles against NCBI ClinVar GRCh38 (17,063 hits), and pre-populates an Ensembl VEP subset (9,766 variants) supplemented by real-time on-demand REST lookup.</li>
          <li><b>Transparent Rule-Based Prioritisation (<code>src/prioritization/engine.py</code>)</b>
            Evaluates 16 ordered, auditable rules (<code>H1</code>&ndash;<code>I4</code>) configurable via <code>config/prioritization.json</code>. Every assignment records the firing rule, evidence tier, score arithmetic, and missing evidence.</li>
          <li><b>Machine Learning Classifier (<code>src/ml/</code>)</b>
            Trains and compares five scikit-learn models on ClinVar-labelled variants with a gene-grouped train/test split. The best interpretable model is saved to <code>models/variant_classifier_v1.joblib</code> and served on the Machine Learning page.</li>
        </ol>
      </div>

      <div class="panel">
        <div class="panel-head"><h3>Variant Classification Rules</h3></div>
        ${rows(Object.entries(v.definitions).map(([k, def]) => [k, esc(def), true]))}
      </div>`;
  } catch (err) {
    host.innerHTML = errorHTML(err.message);
  }
}

/* =========================================================================
   BOOT
   ========================================================================= */

const PAGES = {
  '/': pageDashboard,
  '/investigate': pageInvestigate,
  '/evidence': pageEvidence,
  '/ml': pageML,
  '/reports': renderReportsWorkspace,
  '/about': pageAbout,
};

async function checkHealth() {
  const el = $('#sb-status');
  try {
    const h = await api('/api/health');
    if (h.ready) {
      el.className = 'pill ok';
      el.innerHTML = `<span class="dot" aria-hidden="true"></span><span>Online &middot; ${bytes(h.database_size_bytes)}</span>`;
    } else {
      el.className = 'pill err';
      el.innerHTML = `<span class="dot" aria-hidden="true"></span><span>Pipeline not run</span>`;
    }
  } catch (_) {
    el.className = 'pill err';
    el.innerHTML = `<span class="dot" aria-hidden="true"></span><span>API unreachable</span>`;
  }
}

window.addEventListener('hashchange', navigate);

/* Charts. Each one is stored as a function that builds its Chart.js config, so
   it can be redrawn with the right colours when the theme changes. */
const charts = {};

function drawChart(id, build) {
  const canvas = document.getElementById(id);
  if (!canvas || !window.Chart) return;
  if (charts[id]) charts[id].chart.destroy();
  const css = getComputedStyle(document.documentElement);
  const c = name => css.getPropertyValue(name).trim();
  charts[id] = { build, chart: new Chart(canvas, build(c)) };
}

function redrawCharts() {
  Object.entries(charts).forEach(([id, { build }]) => drawChart(id, build));
}

/* Writes the value at the end of each horizontal bar. */
const barEndLabels = (color, text) => ({
  id: 'barEndLabels',
  afterDatasetsDraw(chart) {
    const ctx = chart.ctx;
    ctx.save();
    ctx.fillStyle = color;
    ctx.font = '12px "Segoe UI", Arial, sans-serif';
    ctx.textBaseline = 'middle';
    chart.getDatasetMeta(0).data.forEach((bar, i) => ctx.fillText(text(i), bar.x + 6, bar.y));
    ctx.restore();
  },
});

/* Shared plain style. series: [{ label, values, color }] */
function barConfig(c, { labels, series, horizontal = false, max, format = fmt, endLabel, title }) {
  const ticks = { color: c('--text-dim'), font: { size: 12 } };
  const valueAxis = {
    beginAtZero: true, max, border: { display: false },
    grid: { color: c('--border-soft') },
    ticks: { ...ticks, maxTicksLimit: 6, callback: v => new Intl.NumberFormat('en', { notation: 'compact' }).format(v) },
  };
  const labelAxis = {
    border: { color: c('--border') }, grid: { display: false },
    ticks: { ...ticks, autoSkip: false, maxRotation: 0 },
  };
  return {
    type: 'bar',
    data: {
      labels,
      datasets: series.map(s => ({
        label: s.label, data: s.values, backgroundColor: c(s.color),
        borderRadius: 3, maxBarThickness: 22, categoryPercentage: 0.75, barPercentage: 0.85,
      })),
    },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      indexAxis: horizontal ? 'y' : 'x',
      interaction: { mode: 'index', axis: horizontal ? 'y' : 'x', intersect: false },
      layout: { padding: { right: endLabel ? 96 : 4 } },
      scales: horizontal ? { x: valueAxis, y: labelAxis } : { x: labelAxis, y: valueAxis },
      plugins: {
        legend: {
          display: series.length > 1, position: 'top', align: 'start',
          labels: { color: c('--text-dim'), boxWidth: 12, boxHeight: 12 },
        },
        tooltip: {
          callbacks: {
            title: items => (title ? title(items[0].label) : items[0].label),
            label: i => `${i.dataset.label}: ${format(i.raw)}`,
          },
        },
      },
    },
    plugins: endLabel ? [barEndLabels(c('--text-dim'), endLabel)] : [],
  };
}

function wireThemeToggle() {
  const btn = $('#theme-toggle');
  const root = document.documentElement;
  const sync = () => {
    const dark = root.dataset.theme === 'dark';
    btn.textContent = dark ? 'Light mode' : 'Dark mode';
    btn.setAttribute('aria-pressed', String(dark));
  };
  btn.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('gp_theme', root.dataset.theme); } catch (_) { /* not saved */ }
    sync();
    redrawCharts();
  });
  sync();

  // Canvas charts do not follow print CSS, so switch to light while printing.
  let beforePrint = null;
  window.addEventListener('beforeprint', () => {
    if (root.dataset.theme !== 'dark') return;
    beforePrint = 'dark';
    root.dataset.theme = 'light';
    redrawCharts();
  });
  window.addEventListener('afterprint', () => {
    if (!beforePrint) return;
    root.dataset.theme = beforePrint;
    beforePrint = null;
    redrawCharts();
  });
}

document.addEventListener('DOMContentLoaded', () => {
  wireThemeToggle();
  const menuBtn = $('#menuBtn');
  menuBtn.addEventListener('click', () => {
    const open = $('#sidebar').classList.toggle('open');
    menuBtn.setAttribute('aria-expanded', String(open));
  });

  $('#drawer-close').addEventListener('click', closeDrawer);
  $('#drawer-backdrop').addEventListener('click', closeDrawer);
  $('#drawer-pin').addEventListener('click', () => {
    if (!activeDrawerVariant) return;
    togglePin(activeDrawerVariant);
    updateDrawerPinButton();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });

  wireOmniSearch();
  updatePinCounts();
  checkHealth();
  navigate();
});
