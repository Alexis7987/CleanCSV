(() => {
  const state = {
    currentFile: null,
    lastResult: null,
    activeFilter: 'all',
    searchQuery: '',
    licenseKey: localStorage.getItem('cleancsv_license_key') || '',
    isPro: false,
    checkoutUrl: '',
  };

  // DOM Elements
  const dropzone = document.getElementById('dropzone');
  const fileInput = document.getElementById('file-input');
  const browseBtn = document.getElementById('browse-btn');
  const sampleBtn = document.getElementById('sample-btn');
  const currentFileBar = document.getElementById('current-file-bar');
  const currentFileLabel = document.getElementById('current-file-label');
  const resetFileBtn = document.getElementById('reset-file-btn');

  const optCheckMx = document.getElementById('opt-check-mx');
  const optDedupe = document.getElementById('opt-dedupe');
  const optPhone = document.getElementById('opt-phone');
  const optDelimiter = document.getElementById('opt-delimiter');

  const loadingBar = document.getElementById('loading-bar');
  const errorBox = document.getElementById('error-box');
  const resultsSection = document.getElementById('results-section');
  const usageHint = document.getElementById('usage-hint');

  const truncationBanner = document.getElementById('truncation-banner');
  const truncLimit = document.getElementById('trunc-limit');
  const truncTotal = document.getElementById('trunc-total');
  const truncUpgradeBtn = document.getElementById('trunc-upgrade-btn');

  const tableHead = document.getElementById('table-head');
  const tableBody = document.getElementById('table-body');
  const visibleRowsInfo = document.getElementById('visible-rows-info');
  const techMetaInfo = document.getElementById('tech-meta-info');
  const searchInput = document.getElementById('search-input');
  const fixTyposBtn = document.getElementById('fix-typos-btn');
  const fixTyposCount = document.getElementById('fix-typos-count');

  const downloadAllBtn = document.getElementById('download-all-btn');
  const downloadCleanBtn = document.getElementById('download-clean-btn');
  const downloadJsonBtn = document.getElementById('download-json-btn');

  // Pro Modal Elements
  const planBadge = document.getElementById('plan-badge');
  const freeLimitLabel = document.getElementById('free-limit-label');
  const openProBtn = document.getElementById('open-pro-btn');
  const closeProBtn = document.getElementById('close-pro-btn');
  const proModal = document.getElementById('pro-modal');
  const checkoutLink = document.getElementById('checkout-link');
  const checkoutHint = document.getElementById('checkout-hint');
  const licenseInput = document.getElementById('license-input');
  const activateLicenseBtn = document.getElementById('activate-license-btn');
  const licenseFeedback = document.getElementById('license-feedback');

  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function updateProUI(isPro) {
    state.isPro = isPro;
    if (isPro) {
      planBadge.textContent = 'Licence active · Lignes illimitées';
      planBadge.className = 'text-xs font-mono text-emerald-700 font-medium';
      openProBtn.textContent = 'Gérer la licence';
    } else {
      const limitVal = freeLimitLabel ? freeLimitLabel.textContent : '50';
      planBadge.innerHTML = `Gratuit (<span id="free-limit-label">${limitVal}</span> lignes max)`;
      planBadge.className = 'text-xs text-muted font-mono';
      openProBtn.textContent = "Débloquer l'illimité (19 €/mois)";
    }
  }

  async function initApp() {
    try {
      const res = await fetch('/api/health');
      if (res.ok) {
        const data = await res.json();
        if (freeLimitLabel) freeLimitLabel.textContent = data.free_row_limit || 50;
        state.checkoutUrl = data.checkout_url || '';
        if (state.checkoutUrl) {
          checkoutLink.href = state.checkoutUrl;
        } else {
          checkoutLink.href = '#';
          checkoutHint.classList.remove('hidden');
        }
      }
    } catch (_) {
      // Ignore network hiccup on init
    }

    if (state.licenseKey) {
      licenseInput.value = state.licenseKey;
      await verifySavedLicense(state.licenseKey, true);
    }
  }

  async function verifySavedLicense(key, silent = false) {
    try {
      const res = await fetch('/api/verify-license', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ license_key: key }),
      });
      if (res.ok) {
        localStorage.setItem('cleancsv_license_key', key);
        state.licenseKey = key;
        updateProUI(true);
        if (!silent) {
          licenseFeedback.textContent = 'Clé enregistrée. La limite de lignes est levée.';
          licenseFeedback.className = 'text-xs text-emerald-700';
          licenseFeedback.classList.remove('hidden');
        }
        if (state.currentFile) {
          await processFile(state.currentFile);
        }
        return true;
      } else {
        if (!silent) {
          licenseFeedback.textContent = 'Clé non reconnue. Vérifiez la saisie ou la variable PRO_LICENSE_KEYS dans .env.';
          licenseFeedback.className = 'text-xs text-red-700';
          licenseFeedback.classList.remove('hidden');
        }
        updateProUI(false);
        return false;
      }
    } catch (_) {
      if (!silent) {
        licenseFeedback.textContent = 'Impossible de joindre le serveur local.';
        licenseFeedback.className = 'text-xs text-red-700';
        licenseFeedback.classList.remove('hidden');
      }
      return false;
    }
  }

  function showError(msg) {
    errorBox.textContent = msg;
    errorBox.classList.remove('hidden');
  }

  function clearError() {
    errorBox.textContent = '';
    errorBox.classList.add('hidden');
  }

  async function processFile(file) {
    if (!file) return;
    state.currentFile = file;
    clearError();

    currentFileLabel.textContent = `Fichier chargé : ${file.name} (${(file.size / 1024).toFixed(1)} Ko)`;
    currentFileBar.classList.remove('hidden');
    loadingBar.classList.remove('hidden');

    const formData = new FormData();
    formData.append('file', file);
    formData.append('check_mx', optCheckMx.checked ? 'true' : 'false');
    formData.append('dedupe_mode', optDedupe.value);
    formData.append('phone_format', optPhone.value);
    formData.append('export_delimiter', optDelimiter.value);
    formData.append('export_filter', 'all');
    formData.append('license_key', state.licenseKey);

    try {
      const res = await fetch('/api/clean', {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Erreur lors de la lecture du fichier CSV.');
      }
      state.lastResult = data;
      updateProUI(Boolean(data.is_pro));
      renderResults(data);
    } catch (err) {
      showError(err.message || 'Impossible de traiter ce fichier.');
    } finally {
      loadingBar.classList.add('hidden');
    }
  }

  function renderResults(data) {
    const { stats, headers, rows } = data;
    resultsSection.classList.remove('hidden');
    if (usageHint) usageHint.classList.add('hidden');

    // Truncation warning
    if (stats.truncated) {
      truncLimit.textContent = stats.free_limit;
      truncTotal.textContent = stats.total_input_rows;
      truncationBanner.classList.remove('hidden');
    } else {
      truncationBanner.classList.add('hidden');
    }

    // KPIs
    document.getElementById('kpi-score').textContent = `${stats.quality_score} %`;
    document.getElementById('kpi-score-bar').style.width = `${Math.min(100, Math.max(0, stats.quality_score))}%`;
    document.getElementById('kpi-exploitable').textContent = stats.exploitable_count;
    document.getElementById('kpi-total-sub').textContent = `sur ${stats.processed_rows} lignes analysées`;
    document.getElementById('kpi-duplicates').textContent = stats.duplicate_count;
    document.getElementById('kpi-invalid-emails').textContent = stats.invalid_email_count;
    document.getElementById('kpi-typos-sub').textContent = `${stats.typo_email_count} fautes détectées`;
    document.getElementById('kpi-phones').textContent = stats.phone_fixed_count;
    document.getElementById('kpi-revenue').textContent = `${stats.revenue_exploitable.toLocaleString('fr-FR')} €`;
    document.getElementById('kpi-revenue-risk').textContent = `${stats.revenue_at_risk.toLocaleString('fr-FR')} € sur lignes en erreur`;

    // Filter counters
    const exploitableRows = rows.filter((r) => r._meta && r._meta.is_exploitable);
    const duplicateRows = rows.filter((r) => r._meta && r._meta.is_duplicate);
    const issueRows = rows.filter((r) => r._meta && !r._meta.is_exploitable);

    document.getElementById('count-all').textContent = rows.length;
    document.getElementById('count-exploitable').textContent = exploitableRows.length;
    document.getElementById('count-duplicates').textContent = duplicateRows.length;
    document.getElementById('count-issues').textContent = issueRows.length;

    const typoCount = rows.filter((r) => r.Suggestion_Email).length;
    if (typoCount > 0) {
      fixTyposCount.textContent = typoCount;
      fixTyposBtn.classList.remove('hidden');
    } else {
      fixTyposBtn.classList.add('hidden');
    }

    const sepLabel = stats.delimiter_detected === '\t' ? 'TAB' : stats.delimiter_detected;
    techMetaInfo.textContent = `Encodage : ${stats.encoding_detected} · Séparateur : "${sepLabel}" · MX : ${stats.dnspython_active ? 'dnspython' : 'résolveur système'}`;

    renderTable(headers, rows);
  }

  function renderBadge(colName, val) {
    const safe = escapeHtml(val);
    if (colName === 'Statut_Global') {
      if (val === 'Exploitable') {
        return `<span class="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-emerald-50 text-emerald-800 border border-emerald-200">${safe}</span>`;
      }
      return `<span class="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-red-50 text-red-800 border border-red-200">${safe}</span>`;
    }
    if (colName === 'Doublon') {
      if (val === 'Unique') {
        return `<span class="text-xs text-muted">${safe}</span>`;
      }
      return `<span class="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-amber-50 text-amber-800 border border-amber-200">${safe}</span>`;
    }
    if (colName === 'Statut_Email') {
      if (val === 'Valide') {
        return `<span class="text-xs font-medium text-emerald-700">${safe}</span>`;
      }
      return `<span class="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-red-50 text-red-800 border border-red-200">${safe}</span>`;
    }
    if (colName === 'Suggestion_Email' && val) {
      return `<span class="text-xs font-mono text-amber-800 bg-amber-50 px-1.5 py-0.5 rounded border border-amber-200">${safe}</span>`;
    }
    if (colName === 'Email' || colName === 'Téléphone' || colName === 'Telephone' || colName === 'Montant_EUR') {
      return `<span class="font-mono text-xs text-ink tabular-nums">${safe}</span>`;
    }
    if (colName === 'Nom') {
      return `<span class="font-semibold text-ink">${safe}</span>`;
    }
    return safe;
  }

  function renderTable(headers, rows) {
    // Render Header (sans uppercase forcé)
    const headCells = ['<th class="px-3 py-2.5 text-muted font-mono font-normal w-10">#</th>']
      .concat(headers.map((h) => `<th class="px-3 py-2.5 font-semibold text-ink whitespace-nowrap">${escapeHtml(h)}</th>`))
      .join('');
    tableHead.innerHTML = `<tr>${headCells}</tr>`;

    // Filter rows
    const q = state.searchQuery.trim().toLowerCase();
    const filtered = rows.filter((row) => {
      const meta = row._meta || {};
      if (state.activeFilter === 'exploitable' && !meta.is_exploitable) return false;
      if (state.activeFilter === 'duplicates' && !meta.is_duplicate) return false;
      if (state.activeFilter === 'issues' && meta.is_exploitable) return false;
      if (q) {
        const match = headers.some((h) => String(row[h] || '').toLowerCase().includes(q));
        if (!match) return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      tableBody.innerHTML = `<tr><td colspan="${headers.length + 1}" class="px-4 py-8 text-center text-muted">Aucune ligne ne correspond à ce filtre.</td></tr>`;
      visibleRowsInfo.textContent = '0 ligne affichée';
      return;
    }

    const bodyHtml = filtered
      .map((row) => {
        const rowNum = row._meta ? row._meta.row_num : '';
        const cells = [`<td class="px-3 py-2 text-muted font-mono text-xs tabular-nums">${escapeHtml(rowNum)}</td>`]
          .concat(
            headers.map((h) => `<td class="px-3 py-2 whitespace-nowrap text-ink">${renderBadge(h, row[h])}</td>`)
          )
          .join('');
        return `<tr class="hover:bg-paper transition">${cells}</tr>`;
      })
      .join('');

    tableBody.innerHTML = bodyHtml;
    visibleRowsInfo.textContent = `${filtered.length} ligne(s) affichée(s) sur ${rows.length}`;
  }

  function buildCsvFromRows(headers, rows, delimiter) {
    const escapeCsvCell = (val) => {
      const s = val === null || val === undefined ? '' : String(val);
      if (s.includes(delimiter) || s.includes('"') || s.includes('\n') || s.includes('\r')) {
        return `"${s.replace(/"/g, '""')}"`;
      }
      return s;
    };
    const lines = [headers.map(escapeCsvCell).join(delimiter)];
    for (const r of rows) {
      lines.push(headers.map((h) => escapeCsvCell(r[h])).join(delimiter));
    }
    return '\uFEFF' + lines.join('\r\n');
  }

  function triggerDownload(content, filename, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  // Event Listeners: Upload
  browseBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    fileInput.click();
  });

  dropzone.addEventListener('click', () => fileInput.click());

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) {
      processFile(e.target.files[0]);
    }
  });

  dropzone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropzone.classList.add('drop-active');
  });

  dropzone.addEventListener('dragleave', () => {
    dropzone.classList.remove('drop-active');
  });

  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('drop-active');
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      processFile(e.dataTransfer.files[0]);
    }
  });

  // Sample CSV loader
  sampleBtn.addEventListener('click', async (e) => {
    e.stopPropagation();
    clearError();
    try {
      const res = await fetch('/api/sample-csv');
      if (!res.ok) throw new Error('Impossible de charger le fichier d\'exemple.');
      const text = await res.text();
      const sampleFile = new File([text], 'clients_bruts_test.csv', { type: 'text/csv' });
      await processFile(sampleFile);
    } catch (err) {
      showError(err.message);
    }
  });

  // Re-run on option change if file already loaded
  [optCheckMx, optDedupe, optPhone, optDelimiter].forEach((el) => {
    el.addEventListener('change', () => {
      if (state.currentFile) {
        processFile(state.currentFile);
      }
    });
  });

  // Filter Tabs
  document.querySelectorAll('.filter-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeFilter = btn.dataset.filter;
      document.querySelectorAll('.filter-tab').forEach((b) => {
        b.className = 'filter-tab px-2.5 py-1 text-xs font-medium border-b-2 border-transparent text-muted hover:text-ink';
      });
      btn.className = 'filter-tab px-2.5 py-1 text-xs font-semibold border-b-2 border-ink text-ink';
      if (state.lastResult) {
        renderTable(state.lastResult.headers, state.lastResult.rows);
      }
    });
  });

  // Search Input
  searchInput.addEventListener('input', (e) => {
    state.searchQuery = e.target.value;
    if (state.lastResult) {
      renderTable(state.lastResult.headers, state.lastResult.rows);
    }
  });

  // Downloads
  downloadAllBtn.addEventListener('click', () => {
    if (!state.lastResult) return;
    const csv = buildCsvFromRows(state.lastResult.headers, state.lastResult.rows, optDelimiter.value);
    const baseName = (state.lastResult.filename || 'export').replace(/\.[^.]+$/, '');
    triggerDownload(csv, `${baseName}_propre.csv`, 'text/csv;charset=utf-8;');
  });

  downloadCleanBtn.addEventListener('click', () => {
    if (!state.lastResult) return;
    const cleanRows = state.lastResult.rows.filter((r) => r._meta && r._meta.is_exploitable);
    const csv = buildCsvFromRows(state.lastResult.headers, cleanRows, optDelimiter.value);
    const baseName = (state.lastResult.filename || 'export').replace(/\.[^.]+$/, '');
    triggerDownload(csv, `${baseName}_exploitables.csv`, 'text/csv;charset=utf-8;');
  });

  downloadJsonBtn.addEventListener('click', () => {
    if (!state.lastResult) return;
    const cleanExport = state.lastResult.rows.map((r) => {
      const obj = {};
      for (const h of state.lastResult.headers) obj[h] = r[h];
      return obj;
    });
    const baseName = (state.lastResult.filename || 'export').replace(/\.[^.]+$/, '');
    triggerDownload(JSON.stringify(cleanExport, null, 2), `${baseName}_propre.json`, 'application/json;charset=utf-8;');
  });

  // Modal Controls
  function openModal() {
    proModal.classList.remove('hidden');
    proModal.classList.add('flex');
  }
  function closeModal() {
    proModal.classList.add('hidden');
    proModal.classList.remove('flex');
  }

  openProBtn.addEventListener('click', openModal);
  truncUpgradeBtn.addEventListener('click', openModal);
  closeProBtn.addEventListener('click', closeModal);
  proModal.addEventListener('click', (e) => {
    if (e.target === proModal) closeModal();
  });

  checkoutLink.addEventListener('click', (e) => {
    if (!state.checkoutUrl) {
      e.preventDefault();
      checkoutHint.classList.remove('hidden');
    }
  });

  activateLicenseBtn.addEventListener('click', async () => {
    const key = licenseInput.value.trim();
    if (!key) return;
    await verifySavedLicense(key, false);
  });

  resetFileBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    state.currentFile = null;
    state.lastResult = null;
    fileInput.value = '';
    currentFileBar.classList.add('hidden');
    resultsSection.classList.add('hidden');
    if (usageHint) usageHint.classList.remove('hidden');
    clearError();
  });

  fixTyposBtn.addEventListener('click', () => {
    if (!state.lastResult) return;
    const { headers, rows, stats } = state.lastResult;
    const seenEmails = new Set();

    // Premier passage : appliquer les suggestions d'e-mails
    for (const r of rows) {
      if (r.Suggestion_Email) {
        r.Email = r.Suggestion_Email;
        r.Suggestion_Email = '';
        r.Statut_Email = 'Valide';
        if (r._meta) {
          r._meta.email_valid = true;
          r._meta.issues = (r._meta.issues || []).filter((msg) => !msg.toLowerCase().includes('faute'));
        }
      }
    }

    // Second passage : recalculer doublons et lignes exploitables
    let exploitable = 0;
    let duplicates = 0;
    let invalidEmails = 0;
    let revExploitable = 0;
    let revRisk = 0;

    for (const r of rows) {
      const email = (r.Email || '').trim().toLowerCase();
      const emailValid = !headers.includes('Statut_Email') || r.Statut_Email === 'Valide';
      if (!emailValid) invalidEmails++;

      let isDup = false;
      if (email) {
        if (seenEmails.has(email)) {
          isDup = true;
          duplicates++;
        } else {
          seenEmails.add(email);
        }
      }

      r.Doublon = isDup ? 'Doublon' : 'Unique';
      const isExp = !isDup && emailValid;
      r.Statut_Global = isExp ? 'Exploitable' : 'À corriger';
      if (r._meta) {
        r._meta.is_duplicate = isDup;
        r._meta.is_exploitable = isExp;
      }

      const rawAmt = String(r.Montant_EUR || '').replace(',', '.');
      const amt = parseFloat(rawAmt);
      if (isExp) {
        exploitable++;
        if (!Number.isNaN(amt)) revExploitable += amt;
      } else {
        if (!Number.isNaN(amt)) revRisk += amt;
      }
    }

    stats.exploitable_count = exploitable;
    stats.duplicate_count = duplicates;
    stats.invalid_email_count = invalidEmails;
    stats.typo_email_count = 0;
    stats.revenue_exploitable = Math.round(revExploitable * 100) / 100;
    stats.revenue_at_risk = Math.round(revRisk * 100) / 100;
    stats.quality_score = Math.round((exploitable / Math.max(1, rows.length)) * 1000) / 10;

    renderResults(state.lastResult);
  });

  initApp();
})();
