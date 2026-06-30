/**
 * Arth — Tax Filing Page Logic
 * Depends on: common.js, chat.js, marked.js
 */

// --- Helpers ---
function esc(s) { return s ? String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;') : ''; }
function _inr(n) { return n ? '₹' + parseInt(n).toLocaleString('en-IN') : '₹0'; }
function _fmtInr(v) {
  const n = parseInt(String(v).replace(/[^0-9]/g, ''));
  if (!n) return '';
  const s = String(n);
  if (s.length <= 3) return s;
  return s.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ',') + ',' + s.slice(-3);
}

// --- Tab Switching ---
function switchTaxTab(tab) {
  // Gate: require both Form 16 and AIS before allowing tabs beyond Documents
  if (tab !== 'documents' && !_hasRequiredDocs()) {
    _showDocGateWarning();
    return;
  }
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-pill').forEach(b => { b.classList.remove('active'); b.classList.add('inactive'); });
  const panel = $('tab-' + tab);
  if (panel) panel.classList.add('active');
  const btn = document.querySelector(`[data-tabtax="${tab}"]`);
  if (btn) { btn.classList.add('active'); btn.classList.remove('inactive'); }
  document.querySelector('main').scrollTo({ top: 0, behavior: 'smooth' });
  if (tab === 'personal') prefillPersonalInfo();
  if (tab === 'income') prefillIncomeFields();
  if (tab === 'deductions') prefillDeductions();
  if (tab === 'disclosures') prefillIncomeFields();
  if (typeof trackEvent === 'function') trackEvent('tax_tab_switch', { tab });
  // Persist current tab so returning users land where they left off
  sessionStorage.setItem('arth_tax_tab', tab);
}

function _hasRequiredDocs() {
  // Check if both Form 16 and AIS have been uploaded
  // First: check badge text (set after successful upload in current session)
  const f16Badge = $('badge-form16');
  const aisBadge = $('badge-ais');
  if (f16Badge && f16Badge.textContent.trim() === 'Uploaded'
      && aisBadge && aisBadge.textContent.trim() === 'Uploaded') {
    return true;
  }
  // Fallback: check sessionStorage (persisted across page reloads within session)
  const uploads = JSON.parse(sessionStorage.getItem('arth_tax_uploads') || '{}');
  return uploads.form16 && uploads.ais;
}

function _showDocGateWarning() {
  // Brief toast/flash to tell user to upload documents first
  let toast = $('doc-gate-toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'doc-gate-toast';
    toast.className = 'fixed top-20 left-1/2 -translate-x-1/2 bg-amber-50 border border-amber-300 text-amber-800 px-5 py-3 rounded-xl shadow-lg text-sm font-semibold z-50 transition-opacity duration-300';
    toast.textContent = 'Please upload both Form 16 and AIS before proceeding.';
    document.body.appendChild(toast);
  }
  toast.style.opacity = '1';
  toast.classList.remove('hidden');
  setTimeout(() => { toast.style.opacity = '0'; setTimeout(() => toast.classList.add('hidden'), 300); }, 3000);
}

// --- Card Accordion ---
function toggleCard(id) {
  const card = $('card-' + id);
  if (!card) return;
  card.classList.toggle('open');
}

// --- Document Upload ---
const _taxPendingFiles = { form16: null, ais: null, other_docs: null };

function clearTaxFile(t) {
  _taxPendingFiles[t] = null;
  const info = $(`tax-${t}-file-info`);
  if (info) info.classList.add('hidden');
  const btn = $(`tax-upload-btn-${t}`);
  if (btn) btn.disabled = true;
  const inp = $(`tax-file-input-${t}`);
  if (inp) inp.value = '';
  // Clear any upload error
  const errEl = $(`tax-upload-error-${t}`);
  if (errEl) errEl.classList.add('hidden');
}

function _stageTaxFile(t, files) {
  if (!files || !files.length) return;
  _taxPendingFiles[t] = files[0];
  const info = $(`tax-${t}-file-info`);
  const nameEl = $(`tax-${t}-file-name`);
  if (info && nameEl) {
    nameEl.textContent = files[0].name;
    info.classList.remove('hidden');
  }
  // Clear any previous upload error when a new file is selected
  const errEl = $(`tax-upload-error-${t}`);
  if (errEl) errEl.classList.add('hidden');
  _updateUploadBtnState(t);
}

// Enable/disable upload button based on file + required fields
function _updateUploadBtnState(t) {
  const btn = $(`tax-upload-btn-${t}`);
  if (!btn) return;

  if (!_taxPendingFiles[t]) {
    btn.disabled = true;
    return;
  }

  // AIS requires PAN + DOB for decryption
  if (t === 'ais') {
    const pan = ($('tax-ais-pan')?.value || '').trim();
    const dob = ($('tax-ais-dob')?.value || '').trim().replace(/[^0-9]/g, '');
    if (!pan || pan.length < 10) { btn.disabled = true; return; }
    if (!dob || dob.length < 8) { btn.disabled = true; return; }
    if (!_isValidDOB(dob)) { btn.disabled = true; return; }
  }

  btn.disabled = false;
}

// Validate DOB (ddmmyyyy) and show/hide error
function _isValidDOB(digits) {
  const errEl = $('tax-ais-dob-error');
  if (digits.length < 8) {
    if (errEl) errEl.classList.add('hidden');
    return false;
  }

  const dd = parseInt(digits.slice(0, 2));
  const mm = parseInt(digits.slice(2, 4));
  const yyyy = parseInt(digits.slice(4, 8));

  // Basic range checks
  if (mm < 1 || mm > 12) {
    if (errEl) { errEl.textContent = 'Invalid month'; errEl.classList.remove('hidden'); }
    return false;
  }
  if (dd < 1 || dd > 31) {
    if (errEl) { errEl.textContent = 'Invalid day'; errEl.classList.remove('hidden'); }
    return false;
  }
  if (yyyy < 1940 || yyyy > 2010) {
    if (errEl) { errEl.textContent = 'Invalid year — must be between 1940 and 2010'; errEl.classList.remove('hidden'); }
    return false;
  }

  // Check actual date validity (handles Feb 30, etc.)
  const dateObj = new Date(yyyy, mm - 1, dd);
  if (dateObj.getFullYear() !== yyyy || dateObj.getMonth() !== mm - 1 || dateObj.getDate() !== dd) {
    if (errEl) { errEl.textContent = 'Invalid date — this date does not exist'; errEl.classList.remove('hidden'); }
    return false;
  }

  if (errEl) errEl.classList.add('hidden');
  return true;
}

async function uploadTaxDoc(t) {
  const file = _taxPendingFiles[t];
  if (!file) return;
  const btn = $(`tax-upload-btn-${t}`);
  const prog = $(`tax-upload-progress-${t}`);
  const bar = $(`tax-upload-bar-${t}`);
  const txt = $(`tax-upload-text-${t}`);
  const errEl = $(`tax-upload-error-${t}`);

  btn.disabled = true;
  btn.textContent = 'Uploading...';
  if (errEl) errEl.classList.add('hidden');
  prog.classList.remove('hidden');
  bar.style.width = '10%';

  try {
    const fd = new FormData();
    fd.append('files', file);
    fd.append('doc_type', t);
    // For AIS: construct password from PAN + middle segment + DOB
    if (t === 'ais') {
      const pan = ($('tax-ais-pan')?.value || '').trim().toLowerCase();
      const dob = ($('tax-ais-dob')?.value || '').trim().replace(/[^0-9]/g, '');
      if (pan && dob) {
        fd.append('password', pan + 'GQ39%*g' + dob);
      }
    } else {
      const pw = $(`tax-pdf-password-${t}`)?.value || '';
      if (pw) fd.append('password', pw);
    }
    bar.style.width = '50%';

    const url = t === 'other_docs' ? '/tax/upload-other' : '/tax/upload';
    const res = await fetch(url, { method: 'POST', body: fd });
    bar.style.width = '90%';

    if (res.ok) {
      const data = await res.json();
      const result = data.results && data.results[0];
      if (result && result.error) {
        // Parsing failed — show inline error
        bar.style.width = '0%';
        txt.textContent = '';
        prog.classList.add('hidden');
        _showUploadError(t, result.error);
        btn.textContent = t === 'form16' ? 'Upload Form 16' : t === 'ais' ? 'Upload AIS' : 'Upload & Parse';
        btn.disabled = !_taxPendingFiles[t];
        return;
      }
      bar.style.width = '100%';
      txt.textContent = '✓ Done';
      const badge = $(`badge-${t}`);
      if (badge) {
        badge.textContent = 'Uploaded';
        badge.className = 'px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full badge-done';
      }
      // Persist upload status for tab gate on page reload
      const uploads = JSON.parse(sessionStorage.getItem('arth_tax_uploads') || '{}');
      uploads[t] = true;
      sessionStorage.setItem('arth_tax_uploads', JSON.stringify(uploads));
      // Show uploaded file in list, hide upload area, show "Add more"
      addUploadedFile(t, file.name, result && result.doc_id);
      clearTaxFile(t);
      setTimeout(() => {
        prog.classList.add('hidden');
        const area = $(`tax-upload-area-${t}`);
        if (area) area.classList.add('hidden');
        const addMore = $(`tax-add-more-${t}`);
        if (addMore) addMore.classList.remove('hidden');
      }, 1000);
      // After Form 16 upload, pre-fill PAN/DOB for AIS decryption
      if (t === 'form16') prefillAISCredentials();
      if (typeof trackEvent === 'function') trackEvent('tax_doc_uploaded', { doc_type: t });
    } else {
      txt.textContent = 'Failed';
      _showUploadError(t, 'Upload failed. Please try again.');
      setTimeout(() => prog.classList.add('hidden'), 3000);
    }
  } catch (e) {
    console.error(e);
    txt.textContent = 'Failed';
    _showUploadError(t, 'Network error. Please check your connection and try again.');
    setTimeout(() => prog.classList.add('hidden'), 3000);
  }
  btn.textContent = t === 'form16' ? 'Upload Form 16' : t === 'ais' ? 'Upload AIS' : 'Upload & Parse';
  btn.disabled = !_taxPendingFiles[t];
}

function _showUploadError(docType, errorMsg) {
  const errEl = $(`tax-upload-error-${docType}`);
  if (!errEl) return;

  // Detect password-related errors and show a friendlier message
  const lowerErr = errorMsg.toLowerCase();
  const isPasswordError = lowerErr.includes('password') || lowerErr.includes('decrypt')
    || lowerErr.includes('encrypted') || lowerErr.includes('no text could be extracted')
    || lowerErr.includes('pdfminer') || lowerErr === 'processing failed:'
    || (lowerErr.startsWith('processing failed') && lowerErr.trim().length <= 20);

  if (isPasswordError && docType === 'form16') {
    errEl.innerHTML = '🔒 This PDF appears to be password-protected. Please enter the password above and try again.';
  } else if (isPasswordError && docType === 'ais') {
    errEl.innerHTML = '🔒 AIS decryption failed. Please check the PAN and Date of Birth entered above — they must match exactly what\'s on the income tax portal.';
  } else {
    errEl.textContent = errorMsg;
  }

  errEl.classList.remove('hidden');

  // Highlight the password field for form16
  if (isPasswordError && docType === 'form16') {
    const pwField = $('tax-pdf-password-form16');
    if (pwField) {
      pwField.classList.add('border-red-400', 'ring-1', 'ring-red-300');
      pwField.focus();
      pwField.addEventListener('input', () => {
        pwField.classList.remove('border-red-400', 'ring-1', 'ring-red-300');
        errEl.classList.add('hidden');
      }, { once: true });
    }
  }

  // Highlight PAN/DOB fields for AIS
  if (isPasswordError && docType === 'ais') {
    const panField = $('tax-ais-pan');
    const dobField = $('tax-ais-dob');
    [panField, dobField].forEach(f => {
      if (f) {
        f.classList.add('border-red-400', 'ring-1', 'ring-red-300');
        f.addEventListener('input', () => {
          f.classList.remove('border-red-400', 'ring-1', 'ring-red-300');
          errEl.classList.add('hidden');
        }, { once: true });
      }
    });
    if (panField) panField.focus();
  }
}

// Show uploaded file entry in the list
function addUploadedFile(docType, filename, docId) {
  const list = $(`tax-uploaded-${docType}`);
  if (!list) return;
  list.classList.remove('hidden');
  const item = document.createElement('div');
  item.className = 'flex items-center gap-3 p-3 bg-emerald-50 border border-emerald-100 rounded-xl';
  item.dataset.docId = docId || '';
  item.innerHTML = `
    <span class="text-lg">✅</span>
    <div class="flex-1 min-w-0">
      <p class="text-sm font-bold text-gray-800 truncate">${esc(filename)}</p>
      <p class="text-xs text-emerald-600">Successfully uploaded & parsed</p>
    </div>
    ${docId ? `<button onclick="removeUploadedDoc(${docId}, '${docType}', this.closest('[data-doc-id]'))" class="text-gray-400 hover:text-red-500 transition-colors p-1 rounded-lg hover:bg-red-50" title="Remove document">✕</button>` : ''}
  `;
  list.appendChild(item);
}

async function removeUploadedDoc(docId, docType, itemEl) {
  if (!confirm('Remove this document? The filing will be updated.')) return;
  try {
    const res = await fetch(`/tax/documents/2026-27/${docId}`, { method: 'DELETE' });
    if (!res.ok) { alert('Could not remove document.'); return; }
    // Remove from DOM
    if (itemEl) itemEl.remove();
    // If list is now empty, hide it + reset badge + show upload area
    const list = $(`tax-uploaded-${docType}`);
    if (list && list.children.length === 0) {
      list.classList.add('hidden');
      const area = $(`tax-upload-area-${docType}`);
      if (area) area.classList.remove('hidden');
      const addMore = $(`tax-add-more-${docType}`);
      if (addMore) addMore.classList.add('hidden');
      const badge = $(`badge-${docType}`);
      if (badge) {
        const isRequired = docType !== 'other_docs';
        badge.textContent = isRequired ? 'Required' : 'Optional';
        badge.className = `px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full ${isRequired ? 'badge-required' : 'badge-pending'}`;
      }
    }
    // Refresh summary to reflect re-assembled filing
    await loadSummary();
  } catch (e) { alert('Could not remove document.'); }
}

// Show upload area again (triggered by "+ Add more" button)
function showUploadArea(docType) {
  const area = $(`tax-upload-area-${docType}`);
  if (area) area.classList.remove('hidden');
  const addMore = $(`tax-add-more-${docType}`);
  if (addMore) addMore.classList.add('hidden');
}

// Pre-fill PAN and DOB for AIS from Form 16 source data
async function prefillAISCredentials() {
  try {
    const res = await fetch('/tax/source-data/2026-27');
    if (!res.ok) return;
    const data = await res.json();
    const form16 = data.form16;
    if (!form16) return;

    // Form 16 extraction is usually a list; grab the first entry
    const entry = Array.isArray(form16) ? form16[0] : form16;
    if (!entry) return;

    // Look for PAN in various possible locations
    const pi = entry.personal_info || {};
    const pan = pi.employee_pan || entry.employee_pan || entry.pan ||
      (entry.part_a && entry.part_a.employee && entry.part_a.employee.pan) ||
      (entry.salary && entry.salary.employee_pan) || '';

    // Look for DOB — personal_info has it from Form 16 Part A extraction
    const dob = pi.employee_dob || entry.employee_dob || entry.dob ||
      (entry.part_a && entry.part_a.employee && entry.part_a.employee.dob) || '';

    if (pan) _setIfEmpty('tax-ais-pan', pan.toUpperCase());
    if (dob) _setIfEmpty('tax-ais-dob', dob);
  } catch (e) {
    console.debug('Could not prefill AIS credentials:', e);
  }
}

// Pre-fill Personal Info tab from Form 16 + AIS source data
async function prefillPersonalInfo() {
  try {
    // First try: load saved personal info from the filing
    const piRes = await fetch('/tax/personal-info/2026-27');
    if (piRes.ok) {
      const piData = await piRes.json();
      const pi = piData.personal_info;
      if (pi && (pi.pan || pi.name || pi.first_name)) {
        // Filing has saved personal info — use it
        if (pi.first_name) _setIfEmpty('pi-first-name', pi.first_name);
        if (pi.middle_name) _setIfEmpty('pi-middle-name', pi.middle_name);
        if (pi.last_name) _setIfEmpty('pi-last-name', pi.last_name);
        // Legacy: if only name is set (no first/last), split it
        if (!pi.first_name && pi.name) {
          const parts = pi.name.trim().split(/\s+/);
          _setIfEmpty('pi-first-name', parts[0] || '');
          if (parts.length > 2) _setIfEmpty('pi-middle-name', parts[1] || '');
          _setIfEmpty('pi-last-name', parts.length > 1 ? parts[parts.length - 1] : '');
        }
        if (pi.pan) _setIfEmpty('pi-pan', pi.pan);
        if (pi.aadhaar) {
          const a = pi.aadhaar.replace(/[^0-9]/g, '');
          if (a.length === 12) {
            // Full Aadhaar previously saved — display formatted
            const display = `${a.slice(0,4)} ${a.slice(4,8)} ${a.slice(8)}`;
            _setIfEmpty('pi-aadhaar', display);
          }
          // If it's masked/incomplete, don't put it in the field
        }
        if (pi.dob) _setIfEmpty('pi-dob', pi.dob);
        if (pi.mobile) _setIfEmpty('pi-mobile', pi.mobile);
        if (pi.email) _setIfEmpty('pi-email', pi.email);
        if (pi.address) _setIfEmpty('pi-address', pi.address);
        if (pi.city) _setIfEmpty('pi-city', pi.city);
        if (pi.state) _setIfEmpty('pi-state', pi.state);
        if (pi.pin_code) _setIfEmpty('pi-pin', pi.pin_code);
        if (pi.bank_name) _setIfEmpty('pi-bank-name', pi.bank_name);
        if (pi.bank_account) _setIfEmpty('pi-bank-acct', pi.bank_account);
        if (pi.bank_ifsc) _setIfEmpty('pi-bank-ifsc', pi.bank_ifsc);
        if (pi.bank_type) {
          const sel = $('pi-bank-type');
          if (sel && !sel.value) sel.value = pi.bank_type.charAt(0).toUpperCase() + pi.bank_type.slice(1);
        }
        // Restore badge states based on confirmed_sections
        const confirmed = pi.confirmed_sections || [];
        if (confirmed.includes('identity')) {
          _setBadge('identity', 'Confirmed', 'badge-done');
        } else if (pi.pan || pi.name) {
          _setCardAutoFilled('identity');
        }
        if (confirmed.includes('address')) {
          _setBadge('address', 'Confirmed', 'badge-done');
        } else if (pi.address || pi.city) {
          _setCardAutoFilled('address');
        }
        if (confirmed.includes('bank')) {
          _setBadge('bank', 'Confirmed', 'badge-done');
        } else if (pi.bank_name || pi.bank_account) {
          _setCardAutoFilled('bank');
        }
        return;
      }
    }

    // Fallback: populate from source documents (AIS first, Form 16 as fallback)
    const res = await fetch('/tax/source-data/2026-27');
    if (!res.ok) return;
    const data = await res.json();

    // From AIS first — authoritative source from IT department (overrides Form 16)
    const ais = data.ais;
    if (ais) {
      const aisEntry = Array.isArray(ais) ? ais[0] : ais;
      if (aisEntry) {
        const aisData = aisEntry.ais_data || aisEntry;
        // AIS name/PAN override any previously filled value (e.g. from Form 16 upload)
        if (aisData.name) {
          // AIS gives full name — split into first/last for the separate fields
          const parts = aisData.name.trim().split(/\s+/);
          const fnEl = $('pi-first-name'); if (fnEl) fnEl.value = parts[0] || '';
          if (parts.length > 2) { const mnEl = $('pi-middle-name'); if (mnEl) mnEl.value = parts[1] || ''; }
          const lnEl = $('pi-last-name'); if (lnEl) lnEl.value = parts.length > 1 ? parts[parts.length - 1] : '';
        }
        if (aisData.pan) { const el = $('pi-pan'); if (el) el.value = aisData.pan.toUpperCase(); }
        if (aisData.aadhaar) _setAadhaarHint(aisData.aadhaar);
        if (aisData.mobile) _setIfEmpty('pi-mobile', aisData.mobile);
        if (aisData.email) _setIfEmpty('pi-email', aisData.email);
        if (aisData.address) { _setIfEmpty('pi-address', aisData.address); _applyAddressParsing(aisData.address); }

        // DOB: AIS provides DD/MM/YYYY, input type=date expects YYYY-MM-DD
        if (aisData.dob) {
          const parts = aisData.dob.split('/');
          if (parts.length === 3) {
            const isoDate = `${parts[2]}-${parts[1].padStart(2,'0')}-${parts[0].padStart(2,'0')}`;
            _setIfEmpty('pi-dob', isoDate);
          }
        }
      }
    }

    // From Form 16: fallback for fields AIS didn't fill
    const form16 = data.form16;
    if (form16) {
      const entry = Array.isArray(form16) ? form16[0] : form16;
      if (entry) {
        const pi = entry.personal_info || {};
        const name = pi.employee_name || entry.employee_name || entry.name ||
          (entry.part_a && entry.part_a.employee && entry.part_a.employee.name) ||
          (entry.salary && entry.salary.employee_name) || '';
        const pan = pi.employee_pan || entry.employee_pan || entry.pan ||
          (entry.part_a && entry.part_a.employee && entry.part_a.employee.pan) ||
          (entry.salary && entry.salary.employee_pan) || '';
        const address = pi.employee_address ||
          (entry.part_a && entry.part_a.employee && entry.part_a.employee.address) || '';

        if (name) {
          const parts = name.trim().split(/\s+/);
          _setIfEmpty('pi-first-name', parts[0] || '');
          if (parts.length > 2) _setIfEmpty('pi-middle-name', parts[1] || '');
          _setIfEmpty('pi-last-name', parts.length > 1 ? parts[parts.length - 1] : '');
        }
        if (pan) _setIfEmpty('pi-pan', pan.toUpperCase());
        if (address) { _setIfEmpty('pi-address', address); _applyAddressParsing(address); }
      }
    }

    _updateIdentityBadge();
    if ($('pi-address')?.value || $('pi-city')?.value) _setCardAutoFilled('address');
    if ($('pi-bank-name')?.value || $('pi-bank-acct')?.value) _setCardAutoFilled('bank');
  } catch (e) {
    console.debug('Could not prefill personal info:', e);
  }
}

function _updateIdentityBadge() {
  if ($('pi-pan')?.value) {
    _setCardAutoFilled('identity');
  }
}

// --- Income Sources Pre-fill + Reconciliation Flags ---
let _incomePrefilledOnce = false;

async function prefillIncomeFields() {
  if (_incomePrefilledOnce) return;
  _incomePrefilledOnce = true;

  try {
    // === STEP 1: Load filing data (user's confirmed/entered data — highest priority) ===
    let _confirmedSections = [];
    let filingIncome = {};
    let filingSummary = null;
    try {
      const summaryRes = await fetch('/tax/summary/2026-27');
      if (summaryRes.ok) {
        const summaryData = await summaryRes.json();
        filingSummary = summaryData.summary;
        _confirmedSections = filingSummary?.confirmed_sections || [];
        filingIncome = filingSummary?.income || {};
      }
    } catch (e) { /* non-critical */ }

    // --- Filing: Salary ---
    const filingSal = filingIncome.salary || {};
    if (filingSal.gross_salary) {
      _setIfEmpty('tax-f-employer-name', filingSal.employer_name || '');
      _setIfEmpty('tax-f-employer-tan', filingSal.employer_tan || '');
      _setIfEmpty('tax-f-employer-address', filingSal.employer_address || '');
      _setIfEmpty('tax-f-employer-city', filingSal.employer_city || '');
      _setIfEmpty('tax-f-employer-state', filingSal.employer_state || '');
      _setIfEmpty('tax-f-employer-pin', filingSal.employer_pin_code || '');
      _setIfEmpty('tax-f-gross-salary', _fmtInr(filingSal.gross_salary));
      if (filingSal.perquisites) _setIfEmpty('tax-f-perquisites', _fmtInr(filingSal.perquisites));
      if (filingSal.hra_exemption) _setIfEmpty('tax-f-hra-exemption', _fmtInr(filingSal.hra_exemption));
      if (filingSal.lta_exemption) _setIfEmpty('tax-f-lta-exemption', _fmtInr(filingSal.lta_exemption));
      if (filingSal.standard_deduction) _setIfEmpty('tax-f-standard-deduction', _fmtInr(filingSal.standard_deduction));
      if (filingSal.professional_tax) _setIfEmpty('tax-f-professional-tax', _fmtInr(filingSal.professional_tax));
      if (filingSal.tds_deducted) _setIfEmpty('tax-f-tds-deducted', _fmtInr(filingSal.tds_deducted));
      // Summary tiles
      const salTotal = (filingSal.gross_salary || 0) + (filingSal.perquisites || 0);
      const el = $('salary-summary-amount');
      if (el) el.textContent = _inr(salTotal);
      const sGross = $('salary-s-gross');
      if (sGross) sGross.textContent = _inr(filingSal.gross_salary);
      const sPerq = $('salary-s-perq');
      if (sPerq) sPerq.textContent = filingSal.perquisites ? _inr(filingSal.perquisites) : '₹0';
      const sExempt = $('salary-s-exempt');
      const totalExempt = (filingSal.hra_exemption || 0) + (filingSal.lta_exemption || 0) + (filingSal.other_exemptions || 0);
      if (sExempt) sExempt.textContent = totalExempt ? _inr(totalExempt) : '₹0';
    }

    // --- Filing: Interest ---
    const filingInt = filingIncome.interest_income || {};
    if (filingInt.savings_interest) _setIfEmpty('tax-m-savings-interest', _fmtInr(filingInt.savings_interest));
    if (filingInt.fd_interest) _setIfEmpty('tax-m-fd-interest', _fmtInr(filingInt.fd_interest));
    if (filingInt.rd_interest) _setIfEmpty('tax-m-rd-interest', _fmtInr(filingInt.rd_interest));
    // Summary tiles from filing
    {
      const totalInterest = (filingInt.savings_interest || 0) + (filingInt.fd_interest || 0) + (filingInt.rd_interest || 0);
      if (totalInterest) {
        const intEl = $('interest-summary-amount');
        if (intEl) intEl.textContent = _inr(totalInterest);
        const sSav = $('interest-s-savings');
        if (sSav) sSav.textContent = filingInt.savings_interest ? _inr(filingInt.savings_interest) : '—';
        const sFd = $('interest-s-fd');
        if (sFd) sFd.textContent = (filingInt.fd_interest || 0) + (filingInt.rd_interest || 0) ? _inr((filingInt.fd_interest || 0) + (filingInt.rd_interest || 0)) : '—';
      }
    }

    // --- Filing: Capital Gains ---
    const filingCG = filingIncome.capital_gains || {};
    if (filingCG.equity_stcg) _setIfEmpty('tax-m-equity-stcg', _fmtInr(filingCG.equity_stcg));
    if (filingCG.equity_ltcg) _setIfEmpty('tax-m-equity-ltcg', _fmtInr(filingCG.equity_ltcg));
    if (filingCG.mf_stcg) _setIfEmpty('tax-m-mf-stcg', _fmtInr(filingCG.mf_stcg));
    if (filingCG.mf_ltcg) _setIfEmpty('tax-m-mf-ltcg', _fmtInr(filingCG.mf_ltcg));
    if (filingCG.debt_stcg) _setIfEmpty('tax-m-debt-stcg', _fmtInr(filingCG.debt_stcg));
    if (filingCG.debt_ltcg) _setIfEmpty('tax-m-debt-ltcg', _fmtInr(filingCG.debt_ltcg));
    // Summary tiles from filing
    {
      const totalSTCG = (filingCG.equity_stcg || 0) + (filingCG.mf_stcg || 0) + (filingCG.debt_stcg || 0);
      const totalLTCG = (filingCG.equity_ltcg || 0) + (filingCG.mf_ltcg || 0) + (filingCG.debt_ltcg || 0);
      const totalGain = totalSTCG + totalLTCG;
      if (totalGain) {
        const cgEl = $('capgains-summary-amount');
        if (cgEl) cgEl.textContent = _inr(Math.round(totalGain));
        const sStcg = $('capgains-s-stcg');
        if (sStcg) sStcg.textContent = totalSTCG ? _inr(Math.round(totalSTCG)) : '—';
        const sLtcg = $('capgains-s-ltcg');
        if (sLtcg) sLtcg.textContent = totalLTCG ? _inr(Math.round(totalLTCG)) : '—';
        const sNet = $('capgains-s-net');
        if (sNet) sNet.textContent = _inr(Math.round(totalGain));
      }
    }

    // --- Filing: Dividends ---
    const filingDiv = filingIncome.dividend_income || {};
    if (filingDiv.total) {
      _setIfEmpty('tax-m-dividend', _fmtInr(filingDiv.total));
      const divSummary = $('dividends-summary-amount');
      if (divSummary) divSummary.textContent = _inr(filingDiv.total);
      const sTotal = $('dividends-s-total');
      if (sTotal) sTotal.textContent = _inr(filingDiv.total);
    }

    // --- Filing: Other income ---
    const filingOther = filingIncome.other_income || {};
    if (filingOther.other_sources) _setIfEmpty('tax-m-other-sources', _fmtInr(filingOther.other_sources));

    // --- Filing: Crypto ---
    const filingCrypto = filingIncome.crypto_income || {};
    if (filingCrypto.gains) _setIfEmpty('tax-m-crypto-gains', _fmtInr(filingCrypto.gains));

    // --- Filing: Freelance ---
    const filingFL = filingIncome.freelance_income || {};
    if (filingFL.gross_receipts) _setIfEmpty('tax-m-freelance-receipts', _fmtInr(filingFL.gross_receipts));

    // --- Filing: Winnings ---
    const filingWin = filingIncome.winnings_income || {};
    if (filingWin.total) _setIfEmpty('tax-m-winnings', _fmtInr(filingWin.total));

    // --- Filing: Foreign Assets (Schedule FA) ---
    const filingFA = filingIncome.foreign_assets || {};
    _prefillForeignAccounts(filingFA);

    // --- Filing: Taxes paid ---
    if (filingSummary) {
      if (filingSummary.advance_tax_paid) _setIfEmpty('tax-f-advance-tax', _fmtInr(filingSummary.advance_tax_paid));
      if (filingSummary.self_assessment_tax_paid) _setIfEmpty('tax-f-self-assessment-tax', _fmtInr(filingSummary.self_assessment_tax_paid));
    }

    // === STEP 2: Load source data (AIS/Form16) to fill remaining empty fields ===
    const res = await fetch('/tax/source-data/2026-27');
    if (!res.ok) { _applyBadges(_confirmedSections); return; }
    const data = await res.json();

    const form16 = data.form16;
    const aisRaw = data.ais;
    const f16 = Array.isArray(form16) ? form16[0] : form16;
    const aisEntry = Array.isArray(aisRaw) ? aisRaw[0] : aisRaw;
    const ais = aisEntry ? (aisEntry.ais_data || aisEntry) : null;
    const sal = f16 ? f16.salary : null;

    const flags = []; // reconciliation issues

    // --- Source: Salary (Form 16) ---
    if (sal) {
      _setIfEmpty('tax-f-employer-name', sal.employer_name || '');
      _setIfEmpty('tax-f-employer-tan', sal.employer_tan || '');
      _setIfEmpty('tax-f-employer-address', sal.employer_address || '');
      _setIfEmpty('tax-f-employer-city', sal.employer_city || '');
      _setIfEmpty('tax-f-employer-state', sal.employer_state || '');
      _setIfEmpty('tax-f-employer-pin', sal.employer_pin_code || '');
      _setIfEmpty('tax-f-gross-salary', sal.gross_salary ? _fmtInr(sal.gross_salary) : '');
      _setIfEmpty('tax-f-perquisites', sal.perquisites ? _fmtInr(sal.perquisites) : '');
      _setIfEmpty('tax-f-hra-exemption', sal.hra_exemption ? _fmtInr(sal.hra_exemption) : '');
      _setIfEmpty('tax-f-lta-exemption', sal.lta_exemption ? _fmtInr(sal.lta_exemption) : '');
      _setIfEmpty('tax-f-standard-deduction', sal.standard_deduction ? _fmtInr(sal.standard_deduction) : '');
      _setIfEmpty('tax-f-professional-tax', sal.professional_tax ? _fmtInr(sal.professional_tax) : '');
      _setIfEmpty('tax-f-tds-deducted', sal.tds_deducted ? _fmtInr(sal.tds_deducted) : '');
      // Summary amount on collapsed header
      const salTotal = (sal.gross_salary || 0) + (sal.perquisites || 0);
      const el = $('salary-summary-amount');
      if (el && (!el.textContent || el.textContent === '₹0')) el.textContent = _inr(salTotal);
      // Summary cards
      const sGross = $('salary-s-gross');
      if (sGross && !sGross.textContent) sGross.textContent = _inr(sal.gross_salary);
      const sPerq = $('salary-s-perq');
      if (sPerq && !sPerq.textContent) sPerq.textContent = sal.perquisites ? _inr(sal.perquisites) : '₹0';
      const sExempt = $('salary-s-exempt');
      const totalExempt = (sal.hra_exemption || 0) + (sal.lta_exemption || 0) + (sal.other_exemptions || 0);
      if (sExempt && !sExempt.textContent) sExempt.textContent = totalExempt ? _inr(totalExempt) : '₹0';
    }

    // Salary breakup from Form 16 Annexure
    if (f16 && f16.salary && f16.salary.salary_breakup && f16.salary.salary_breakup.length > 0) {
      _renderSalaryBreakup(f16.salary.salary_breakup);
    }

    // Reconcile: compare salary between Form 16 and AIS
    if (sal && ais && ais.salary_entries && ais.salary_entries.length > 0) {
      const aisSalary = ais.salary_entries.reduce((sum, e) => sum + (e.amount_paid || 0), 0);
      const f16Gross = sal.gross_salary || 0;
      if (Math.abs(aisSalary - f16Gross) > 1000) {
        const f16Total = f16Gross + (sal.perquisites || 0);
        if (Math.abs(aisSalary - f16Total) >= 1000) {
          flags.push({
            card: 'salary',
            severity: 'warning',
            message: `Salary mismatch: Form 16 gross + perquisites = ${_inr(f16Total)}, AIS reports ${_inr(aisSalary)}. Verify with employer if difference is significant.`,
            askArth: 'My Form 16 and AIS salary numbers don\'t match. Help me reconcile — which figure should I use for ITR filing?',
          });
        }
      }
      // TDS cross-check
      const aisTDS = ais.salary_entries.reduce((sum, e) => sum + (e.tds_deducted || 0), 0);
      const f16TDS = sal.tds_deducted || 0;
      if (Math.abs(aisTDS - f16TDS) > 100) {
        flags.push({
          card: 'salary',
          severity: 'info',
          message: `TDS: Form 16 = ${_inr(f16TDS)}, AIS = ${_inr(aisTDS)}. Minor differences are normal due to timing.`,
        });
      }
    }

    // --- Source: Interest Income (AIS) ---
    if (ais && ais.interest_entries && ais.interest_entries.length > 0) {
      let savings = 0, fd = 0, rd = 0;
      ais.interest_entries.forEach(e => {
        const amt = e.interest_amount || 0;
        if (e.type === 'fd') fd += amt;
        else if (e.type === 'rd') rd += amt;
        else savings += amt;
      });
      if (savings) _setIfEmpty('tax-m-savings-interest', _fmtInr(savings));
      if (fd) _setIfEmpty('tax-m-fd-interest', _fmtInr(fd));
      if (rd) _setIfEmpty('tax-m-rd-interest', _fmtInr(rd));
      // Summary tiles
      const totalInterest = savings + fd + rd;
      const intEl = $('interest-summary-amount');
      if (intEl) intEl.textContent = _inr(totalInterest);
      const sSav = $('interest-s-savings');
      if (sSav) sSav.textContent = savings ? _inr(savings) : '—';
      const sFd = $('interest-s-fd');
      if (sFd) sFd.textContent = (fd + rd) ? _inr(fd + rd) : '—';
      const sTta = $('interest-s-80tta');
      if (sTta && savings > 0) sTta.textContent = _inr(Math.min(savings, 10000));
      // Bank-wise detail table
      _renderDetailTable('interest-detail-table', 'Bank/Payer', 'Amount',
        ais.interest_entries.map(e => [e.payer_name || 'Unknown', _inr(e.interest_amount || 0)]));
    }

    // --- Source: Capital Gains (AIS) ---
    if (ais && ais.capital_gains_entries && ais.capital_gains_entries.length > 0) {
      let eqSTCG = 0, eqLTCG = 0, mfSTCG = 0, mfLTCG = 0, debtSTCG = 0, debtLTCG = 0;
      ais.capital_gains_entries.forEach(e => {
        const gain = e.gain || 0;
        if (e.type === 'equity') {
          if (e.purchase_value === 0) eqLTCG += gain;
          else eqSTCG += gain;
        } else if (e.type === 'mf') {
          if (e.purchase_value === 0) mfLTCG += gain;
          else mfSTCG += gain;
        } else {
          debtSTCG += gain;
        }
      });
      if (eqSTCG) _setIfEmpty('tax-m-equity-stcg', _fmtInr(Math.round(eqSTCG)));
      if (eqLTCG) _setIfEmpty('tax-m-equity-ltcg', _fmtInr(Math.round(eqLTCG)));
      if (mfSTCG) _setIfEmpty('tax-m-mf-stcg', _fmtInr(Math.round(mfSTCG)));
      if (mfLTCG) _setIfEmpty('tax-m-mf-ltcg', _fmtInr(Math.round(mfLTCG)));
      if (debtSTCG) _setIfEmpty('tax-m-debt-stcg', _fmtInr(Math.round(debtSTCG)));
      if (debtLTCG) _setIfEmpty('tax-m-debt-ltcg', _fmtInr(Math.round(debtLTCG)));

      // Summary tiles
      const totalSTCG = eqSTCG + mfSTCG + debtSTCG;
      const totalLTCG = eqLTCG + mfLTCG + debtLTCG;
      const totalGain = totalSTCG + totalLTCG;
      const cgEl = $('capgains-summary-amount');
      if (cgEl && (!cgEl.textContent || cgEl.textContent === '₹0')) cgEl.textContent = _inr(Math.round(totalGain));
      const sStcg = $('capgains-s-stcg');
      if (sStcg && sStcg.textContent === '—') sStcg.textContent = totalSTCG ? _inr(Math.round(totalSTCG)) : '—';
      const sLtcg = $('capgains-s-ltcg');
      if (sLtcg && sLtcg.textContent === '—') sLtcg.textContent = totalLTCG ? _inr(Math.round(totalLTCG)) : '—';
      const sNet = $('capgains-s-net');
      if (sNet && sNet.textContent === '—') sNet.textContent = totalGain ? _inr(Math.round(totalGain)) : '—';
      // Source hint
      const eqCount = ais.capital_gains_entries.filter(e => e.type === 'equity').length;
      const mfCount = ais.capital_gains_entries.filter(e => e.type === 'mf').length;
      const hintEl = $('capgains-source-hint');
      if (hintEl) hintEl.textContent = `${eqCount} equity + ${mfCount} MF transactions`;
    }

    // --- Source: Dividends (AIS) ---
    if (ais && ais.dividend_entries && ais.dividend_entries.length > 0) {
      const totalDiv = ais.dividend_entries.reduce((sum, e) => sum + (e.amount || 0), 0);
      if (totalDiv) _setIfEmpty('tax-m-dividend', _fmtInr(totalDiv));
      // Summary tiles
      const divSummary = $('dividends-summary-amount');
      if (divSummary && (!divSummary.textContent || divSummary.textContent === '₹0')) divSummary.textContent = _inr(totalDiv);
      const sTotal = $('dividends-s-total');
      if (sTotal && !sTotal.textContent) sTotal.textContent = _inr(totalDiv);
      const sCount = $('dividends-s-count');
      if (sCount) sCount.textContent = `${ais.dividend_entries.length} companies`;
      // Company-wise detail table
      _renderDetailTable('dividend-detail-table', 'Company', 'Dividend',
        ais.dividend_entries.filter(e => e.amount > 0).map(e => [e.payer_name || 'Unknown', _inr(e.amount)]));
    }

    // --- Source: Other entries (AIS) ---
    if (ais && ais.other_entries && ais.other_entries.length > 0) {
      const totalOther = ais.other_entries.reduce((sum, e) => sum + (e.amount || 0), 0);
      if (totalOther) _setIfEmpty('tax-m-other-sources', _fmtInr(totalOther));
    }

    // --- Source: Taxes Paid (Form 16 + AIS) ---
    if (sal) {
      const tdsAmount = sal.tds_deposited || sal.tds_deducted || 0;
      if (tdsAmount) _setIfEmpty('tax-f-tds-deposited', _fmtInr(tdsAmount));
    }
    if (ais) {
      if (ais.advance_tax_paid) _setIfEmpty('tax-f-advance-tax', _fmtInr(ais.advance_tax_paid));
      if (ais.self_assessment_tax_paid) _setIfEmpty('tax-f-self-assessment-tax', _fmtInr(ais.self_assessment_tax_paid));
    }

    // --- Render reconciliation flags ---
    _renderReconciliationFlags(flags);

    // === STEP 3: Apply badges based on data + confirmation status ===
    _applyBadges(_confirmedSections);

  } catch (e) {
    console.debug('Could not prefill income fields:', e);
  }
}

// Badge logic: confirmed > review (has data) > pending (no data)
function _applyBadges(confirmedSections) {
  const sections = {
    salary: ['tax-f-gross-salary'],
    interest: ['tax-m-savings-interest', 'tax-m-fd-interest', 'tax-m-rd-interest'],
    capgains: ['tax-m-equity-stcg', 'tax-m-equity-ltcg', 'tax-m-mf-stcg', 'tax-m-mf-ltcg', 'tax-m-debt-stcg', 'tax-m-debt-ltcg'],
    dividends: ['tax-m-dividend'],
    crypto: ['tax-m-crypto-gains'],
    freelance: ['tax-m-freelance-receipts'],
    winnings: ['tax-m-winnings'],
  };

  for (const [section, fields] of Object.entries(sections)) {
    const hasData = fields.some(id => { const el = $(id); return el && el.value && el.value !== '0' && el.value.trim() !== ''; });
    if (confirmedSections.includes(section)) {
      _setBadge(section, 'Confirmed', 'badge-done');
      const btn = $(`confirm-income-${section}`); if (btn) btn.classList.add('hidden');
    } else if (hasData) {
      _setBadge(section, 'Review', 'badge-autofilled');
    }
    // else: stays Pending (default from HTML)
  }
}

// --- Deductions Pre-fill ---
let _deductionsPrefilledOnce = false;

async function prefillDeductions() {
  if (_deductionsPrefilledOnce) return;
  _deductionsPrefilledOnce = true;

  try {
    const res = await fetch('/tax/source-data/2026-27');
    if (!res.ok) return;
    const data = await res.json();

    const form16 = data.form16;
    const f16 = Array.isArray(form16) ? form16[0] : form16;
    const sal = f16 ? f16.salary : null;

    // --- From Form 16: EPF, NPS Employer ---
    if (sal) {
      // EPF contribution (employee share from Form 16 deductions)
      const deductions = f16.deductions || {};
      if (deductions.epf_contribution) _setIfEmpty('tax-f-epf', _fmtInr(deductions.epf_contribution));

      // NPS Employer 80CCD(2) — often in Form 16 Part B deductions
      if (deductions.employer_nps_80ccd2) _setIfEmpty('tax-f-employer-nps', _fmtInr(deductions.employer_nps_80ccd2));
      // Also check salary breakup for NPS component
      if (sal.salary_breakup) {
        const npsComp = sal.salary_breakup.find(c => c.component === 'ANN_NPS' || (c.component || '').toLowerCase().includes('nps'));
        if (npsComp && npsComp.amount) _setIfEmpty('tax-f-employer-nps', _fmtInr(npsComp.amount));
      }
    }

    // --- From saved filing (previously entered values) ---
    const filingRes = await fetch('/tax/summary/2026-27');
    if (filingRes.ok) {
      const filingData = await filingRes.json();
      const ded = filingData.summary?.deductions;
      if (ded) {
        if (ded.epf_contribution) _setIfEmpty('tax-f-epf', _fmtInr(ded.epf_contribution));
        if (ded.ppf_contribution) _setIfEmpty('tax-f-ppf', _fmtInr(ded.ppf_contribution));
        if (ded.elss_investment) _setIfEmpty('tax-f-elss', _fmtInr(ded.elss_investment));
        if (ded.life_insurance) _setIfEmpty('tax-f-lic', _fmtInr(ded.life_insurance));
        if (ded.home_loan_principal) _setIfEmpty('tax-f-hlp', _fmtInr(ded.home_loan_principal));
        if (ded.tuition_fees) _setIfEmpty('tax-f-tuition', _fmtInr(ded.tuition_fees));
        if (ded.nsc) _setIfEmpty('tax-f-nsc', _fmtInr(ded.nsc));
        if (ded.tax_saver_fd) _setIfEmpty('tax-f-tax-saver-fd', _fmtInr(ded.tax_saver_fd));
        if (ded.sukanya_samriddhi) _setIfEmpty('tax-f-sukanya', _fmtInr(ded.sukanya_samriddhi));
        if (ded.nps_additional) _setIfEmpty('tax-f-nps', _fmtInr(ded.nps_additional));
        if (ded.employer_nps_80ccd2) _setIfEmpty('tax-f-employer-nps', _fmtInr(ded.employer_nps_80ccd2));
        if (ded.self_premium) _setIfEmpty('tax-f-80d-self', _fmtInr(ded.self_premium));
        if (ded.parents_premium) _setIfEmpty('tax-f-80d-parents', _fmtInr(ded.parents_premium));
        if (ded.preventive_health) _setIfEmpty('tax-f-80d-checkup', _fmtInr(ded.preventive_health));
        if (ded.education_loan_interest) _setIfEmpty('tax-f-80e', _fmtInr(ded.education_loan_interest));
        if (ded.ev_loan_interest) _setIfEmpty('tax-f-80eeb', _fmtInr(ded.ev_loan_interest));
        if (ded.donations_100_pct) _setIfEmpty('tax-f-80g-100', _fmtInr(ded.donations_100_pct));
        if (ded.donations_50_pct) _setIfEmpty('tax-f-80g-50', _fmtInr(ded.donations_50_pct));
        if (ded.rent_80gg_monthly) _setIfEmpty('tax-f-80gg-rent', _fmtInr(ded.rent_80gg_monthly));
        if (ded.rent_80gg_months) _setIfEmpty('tax-f-80gg-months', String(ded.rent_80gg_months));
        if (ded.disability_dependent) _setIfEmpty('tax-f-80dd', _fmtInr(ded.disability_dependent));
        if (ded.disability_self) _setIfEmpty('tax-f-80u', _fmtInr(ded.disability_self));
        if (ded.specified_disease) _setIfEmpty('tax-f-80ddb', _fmtInr(ded.specified_disease));
      }

      // Taxes paid
      const filing = filingData.summary;
      if (filing) {
        if (filing.advance_tax_paid) _setIfEmpty('tax-f-advance-tax', _fmtInr(filing.advance_tax_paid));
        if (filing.self_assessment_tax_paid) _setIfEmpty('tax-f-self-assessment-tax', _fmtInr(filing.self_assessment_tax_paid));
      }
    }

    // --- 80TTA auto-compute from interest income ---
    const savingsInterest = _numVal('tax-m-savings-interest') + _numVal('tax-m-po-savings-interest');
    const ttaDeduction = Math.min(savingsInterest, 10000);
    const ttaEl = $('ded-sum-80c');
    // Show 80TTA in the summary
    if (savingsInterest > 0) {
      // This is informational — 80TTA is auto-applied during computation
    }

    // --- TDS from salary (carry over from income tab) ---
    const tdsVal = _numVal('tax-f-tds-deducted');
    if (tdsVal) _setIfEmpty('tax-f-tds-deposited', $('tax-f-tds-deducted')?.value || '');

    // Also try AIS directly for advance/self-assessment tax
    const aisRes = await fetch('/tax/source-data/2026-27');
    if (aisRes.ok) {
      const aisData = await aisRes.json();
      const aisRaw = aisData.ais;
      const aisEntry = Array.isArray(aisRaw) ? aisRaw?.[0] : aisRaw;
      const ais = aisEntry ? (aisEntry.ais_data || aisEntry) : null;
      if (ais) {
        if (ais.advance_tax_paid) _setIfEmpty('tax-f-advance-tax', _fmtInr(ais.advance_tax_paid));
        if (ais.self_assessment_tax_paid) _setIfEmpty('tax-f-self-assessment-tax', _fmtInr(ais.self_assessment_tax_paid));

        // Non-salary TDS: sum TDS from interest, dividends, other entries
        let nonSalaryTds = 0;
        if (ais.interest_entries) nonSalaryTds += ais.interest_entries.reduce((s, e) => s + (e.tds_deducted || 0), 0);
        if (ais.dividend_entries) nonSalaryTds += ais.dividend_entries.reduce((s, e) => s + (e.tds_deducted || 0), 0);
        if (ais.other_entries) nonSalaryTds += ais.other_entries.reduce((s, e) => s + (e.tds || 0), 0);
        if (nonSalaryTds) _setIfEmpty('tax-f-tds-non-salary', _fmtInr(Math.round(nonSalaryTds)));

        // TCS (if reported in AIS)
        if (ais.tcs_paid) _setIfEmpty('tax-f-tcs', _fmtInr(ais.tcs_paid));
      }
      // TDS from Form 16 salary
      const f16 = aisData.form16;
      const entry = Array.isArray(f16) ? f16?.[0] : f16;
      if (entry?.salary) {
        const tds = entry.salary.tds_deposited || entry.salary.tds_deducted || 0;
        if (tds) _setIfEmpty('tax-f-tds-deposited', _fmtInr(tds));
      }
    }

    // Sync summary tiles after prefill
    _syncDeductionsSummary();
    _syncTaxesPaidSummary();

  } catch (e) {
    console.debug('Could not prefill deductions:', e);
  }
}

// --- Salary Detail Modal ---

function openSalaryDetail() {
  const modal = $('salary-detail-modal');
  if (modal) {
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }
  _updateSalaryAccordionSummaries();
  if (typeof trackEvent === 'function') trackEvent('salary_detail_opened');
}

function closeSalaryDetail() {
  const modal = $('salary-detail-modal');
  if (modal) {
    modal.classList.add('hidden');
    document.body.style.overflow = '';
  }
}

// Close modals on backdrop click or ESC key
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { closeSalaryDetail(); closeInterestDetail(); closeCapgainsDetail(); closeHouseDetail(); closeDividendDetail(); closeDeductionsDetail(); closeTaxesPaidDetail(); }
});
document.addEventListener('click', (e) => {
  const modals = [
    ['salary-detail-modal', closeSalaryDetail],
    ['interest-detail-modal', closeInterestDetail],
    ['capgains-detail-modal', closeCapgainsDetail],
    ['house-detail-modal', closeHouseDetail],
    ['dividend-detail-modal', closeDividendDetail],
    ['deductions-detail-modal', closeDeductionsDetail],
    ['taxes-paid-detail-modal', closeTaxesPaidDetail],
  ];
  for (const [id, fn] of modals) {
    const m = $(id);
    if (m && e.target === m) { fn(); break; }
  }
});

// Accordion toggle for detail sections
function _toggleSalaryAccordion(btn) {
  const item = btn.closest('.salary-accordion-item') || btn.closest('.hp-entry');
  if (!item) return;
  const body = item.querySelector('.sal-accordion-body');
  const chev = item.querySelector('.sal-chev');
  if (!body) return;

  const isOpen = !body.classList.contains('hidden');
  if (isOpen) {
    body.classList.add('hidden');
    if (chev) chev.style.transform = '';
  } else {
    body.classList.remove('hidden');
    if (chev) chev.style.transform = 'rotate(180deg)';
  }
}

function _toggleHpAccordion(el) {
  const item = el.closest('.hp-entry');
  if (!item) return;
  const body = item.querySelector('.sal-accordion-body');
  const chev = el.querySelector('.sal-chev');
  if (!body) return;

  const isOpen = !body.classList.contains('hidden');
  if (isOpen) {
    body.classList.add('hidden');
    if (chev) chev.style.transform = '';
  } else {
    body.classList.remove('hidden');
    if (chev) chev.style.transform = 'rotate(180deg)';
  }
}

// Show section-level totals on accordion headers
function _updateSalaryAccordionSummaries() {
  // Gross salary summary
  const gross = _numVal('tax-f-gross-salary');
  const perq = _numVal('tax-f-perquisites');
  const profits = _numVal('tax-f-profits-lieu');
  const grossTotal = gross + perq + profits;
  const grossEl = $('gross-salary-summary');
  if (grossEl) grossEl.textContent = grossTotal ? _inr(grossTotal) : '';

  // Exemptions summary
  const hra = _numVal('tax-f-hra-exemption');
  const lta = _numVal('tax-f-lta-exemption');
  const otherEx = _numVal('tax-f-other-exempt');
  const exemptTotal = hra + lta + otherEx;
  const exEl = $('exemptions-summary');
  if (exEl) exEl.textContent = exemptTotal ? _inr(exemptTotal) : '';

  // Deductions summary
  const sd = _numVal('tax-f-standard-deduction');
  const pt = _numVal('tax-f-professional-tax');
  const ent = _numVal('tax-f-entertainment');
  const dedTotal = sd + pt + ent;
  const dedEl = $('deductions-summary');
  if (dedEl) dedEl.textContent = dedTotal ? _inr(dedTotal) : '';

  // Breakup summary (count of components)
  const rows = document.querySelectorAll('.salary-breakup-row');
  const bkEl = $('salary-breakup-summary');
  if (bkEl) bkEl.textContent = rows.length ? `${rows.length} components` : '';
}

function _numVal(id) {
  const el = $(id);
  if (!el || !el.value) return 0;
  return parseInt(String(el.value).replace(/[^0-9]/g, '')) || 0;
}

// --- Interest Detail Modal ---

function openInterestDetail() {
  const modal = $('interest-detail-modal');
  if (modal) {
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }
  _updateInterestAccordionSummaries();
  if (typeof trackEvent === 'function') trackEvent('interest_detail_opened');
}

function closeInterestDetail() {
  const modal = $('interest-detail-modal');
  if (modal) {
    modal.classList.add('hidden');
    document.body.style.overflow = '';
  }
}

function saveInterestDetailAndClose() {
  saveAllInputs();
  closeInterestDetail();
  _syncInterestSummaryFromDetail();
}

function _syncInterestSummaryFromDetail() {
  const savings = _numVal('tax-m-savings-interest') + _numVal('tax-m-po-savings-interest');
  const fd = _numVal('tax-m-fd-interest') + _numVal('tax-m-rd-interest');
  const other = _numVal('tax-m-p2p-interest') + _numVal('tax-m-bond-interest') +
    _numVal('tax-m-epf-interest') + _numVal('tax-m-refund-interest') + _numVal('tax-m-other-interest');

  const sSavings = $('interest-s-savings');
  if (sSavings) sSavings.textContent = savings ? _inr(savings) : '—';
  const sFd = $('interest-s-fd');
  if (sFd) sFd.textContent = fd ? _inr(fd) : '—';
  const sOther = $('interest-s-other');
  if (sOther) sOther.textContent = other ? _inr(other) : '—';

  // 80TTA: min(savings interest, 10000)
  const tta = Math.min(savings, 10000);
  const sTta = $('interest-s-80tta');
  if (sTta) sTta.textContent = savings > 0 ? _inr(tta) : '—';

  // Update total on collapsed card header
  const total = savings + fd + other;
  const totalEl = $('interest-summary-amount');
  if (totalEl) totalEl.textContent = total ? _inr(total) : '';
}

function _updateInterestAccordionSummaries() {
  const savEl = $('int-sum-savings');
  const savings = _numVal('tax-m-savings-interest') + _numVal('tax-m-po-savings-interest');
  if (savEl) savEl.textContent = savings ? _inr(savings) : '';

  const fdEl = $('int-sum-fd');
  const fd = _numVal('tax-m-fd-interest') + _numVal('tax-m-rd-interest');
  if (fdEl) fdEl.textContent = fd ? _inr(fd) : '';

  const p2pEl = $('int-sum-p2p');
  const p2p = _numVal('tax-m-p2p-interest') + _numVal('tax-m-bond-interest');
  if (p2pEl) p2pEl.textContent = p2p ? _inr(p2p) : '';

  const epfEl = $('int-sum-epf');
  const epf = _numVal('tax-m-epf-interest');
  if (epfEl) epfEl.textContent = epf ? _inr(epf) : '';

  const refEl = $('int-sum-refund');
  const ref = _numVal('tax-m-refund-interest');
  if (refEl) refEl.textContent = ref ? _inr(ref) : '';

  const othEl = $('int-sum-other');
  const oth = _numVal('tax-m-other-interest');
  if (othEl) othEl.textContent = oth ? _inr(oth) : '';
}

// --- Capital Gains Detail Modal ---

function openCapgainsDetail() {
  const modal = $('capgains-detail-modal');
  if (modal) {
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }
  _updateCapgainsAccordionSummaries();
  if (typeof trackEvent === 'function') trackEvent('capgains_detail_opened');
}

function closeCapgainsDetail() {
  const modal = $('capgains-detail-modal');
  if (modal) {
    modal.classList.add('hidden');
    document.body.style.overflow = '';
  }
}

function saveCapgainsDetailAndClose() {
  saveAllInputs();
  closeCapgainsDetail();
  _syncCapgainsSummaryFromDetail();
}

function _syncCapgainsSummaryFromDetail() {
  const stcg = _numVal('tax-m-equity-stcg') + _numVal('tax-m-mf-stcg') + _numVal('tax-m-debt-stcg');
  const ltcg = _numVal('tax-m-equity-ltcg') + _numVal('tax-m-mf-ltcg') + _numVal('tax-m-debt-ltcg');
  const fno = _numVal('tax-m-fno-profit');
  const net = stcg + ltcg + fno;

  const sStcg = $('capgains-s-stcg');
  if (sStcg) sStcg.textContent = stcg ? _inr(stcg) : '—';
  const sLtcg = $('capgains-s-ltcg');
  if (sLtcg) sLtcg.textContent = ltcg ? _inr(ltcg) : '—';
  const sFno = $('capgains-s-fno');
  if (sFno) sFno.textContent = fno ? _inr(fno) : '—';
  const sNet = $('capgains-s-net');
  if (sNet) sNet.textContent = net ? _inr(net) : '—';

  const totalEl = $('capgains-summary-amount');
  if (totalEl) totalEl.textContent = net ? _inr(net) : '';
}

function _updateCapgainsAccordionSummaries() {
  const eqEl = $('cg-sum-equity');
  const eq = _numVal('tax-m-equity-stcg') + _numVal('tax-m-equity-ltcg') +
    _numVal('tax-m-mf-stcg') + _numVal('tax-m-mf-ltcg') +
    _numVal('tax-m-debt-stcg') + _numVal('tax-m-debt-ltcg');
  if (eqEl) eqEl.textContent = eq ? _inr(eq) : '';

  const fnoEl = $('cg-sum-fno');
  const fno = _numVal('tax-m-fno-profit');
  if (fnoEl) fnoEl.textContent = fno ? _inr(fno) : '';

  const rsuEl = $('cg-sum-rsu');
  const rsuSale = _numVal('tax-m-rsu-sale');
  const rsuCost = _numVal('tax-m-rsu-cost');
  const rsuGain = rsuSale - rsuCost;
  if (rsuEl) rsuEl.textContent = rsuSale ? _inr(rsuGain) : '';

  const propEl = $('cg-sum-property');
  const propSale = _numVal('tax-m-prop-sale');
  const propCost = _numVal('tax-m-prop-cost');
  const propGain = propSale - propCost - _numVal('tax-m-prop-improve');
  if (propEl) propEl.textContent = propSale ? _inr(propGain) : '';

  const goldEl = $('cg-sum-gold');
  const goldSale = _numVal('tax-m-gold-sale');
  const goldCost = _numVal('tax-m-gold-cost');
  if (goldEl) goldEl.textContent = goldSale ? _inr(goldSale - goldCost) : '';
}

// --- House Property Detail Modal ---

let _houseProperties = []; // in-memory list of property entries

function openHouseDetail() {
  const modal = $('house-detail-modal');
  if (modal) {
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }
  // If empty, seed with one self-occupied placeholder
  if (_houseProperties.length === 0) {
    _loadHousePropertiesFromDOM();
  }
  _renderHouseProperties();
  if (typeof trackEvent === 'function') trackEvent('house_detail_opened');
}

function closeHouseDetail() {
  const modal = $('house-detail-modal');
  if (modal) {
    modal.classList.add('hidden');
    document.body.style.overflow = '';
  }
}

function saveHouseDetailAndClose() {
  _collectHousePropertiesFromDOM();
  // Save to backend
  const payload = { house_properties: _houseProperties };
  fetch('/tax/house-property/2026-27', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).catch(() => {});
  closeHouseDetail();
  _syncHouseSummaryFromDetail();
}

function _addHouseProperty(type) {
  _houseProperties.push({ property_type: type, address: '', ownership_pct: 100 });
  _renderHouseProperties();
}

function _removeHouseProperty(idx) {
  _houseProperties.splice(idx, 1);
  _renderHouseProperties();
}

function _loadHousePropertiesFromDOM() {
  // Try loading from existing fields (first open — backward compat)
  // If nothing saved yet, start empty
  _houseProperties = [];
}

function _collectHousePropertiesFromDOM() {
  const list = $('hp-properties-list');
  if (!list) return;
  _houseProperties = [];
  list.querySelectorAll('.hp-entry').forEach(card => {
    const type = card.dataset.type;
    const idx = card.dataset.idx;
    const entry = { property_type: type };
    card.querySelectorAll('[data-field]').forEach(inp => {
      entry[inp.dataset.field] = inp.value || '';
    });
    // Convert numeric fields
    ['ownership_pct', 'annual_rent', 'municipal_tax', 'loan_interest', 'pre_construction_interest'].forEach(f => {
      if (entry[f]) entry[f] = parseFloat(String(entry[f]).replace(/[^0-9.]/g, '')) || 0;
    });
    _houseProperties.push(entry);
  });
}

function _renderHouseProperties() {
  const list = $('hp-properties-list');
  if (!list) return;

  if (_houseProperties.length === 0) {
    list.innerHTML = '<p class="text-sm text-gray-400 italic text-center py-6">No properties added. Use the buttons below to add.</p>';
    return;
  }

  let html = '';
  _houseProperties.forEach((p, idx) => {
    const isSelf = p.property_type === 'self_occupied';
    const icon = isSelf ? '🏡' : '🏢';
    const title = isSelf ? 'Self-Occupied Property' : 'Rented Out Property';
    const subtitle = isSelf ? 'Not given on rent' : 'Given on rent — income taxable';

    html += `<div class="hp-entry border border-gray-200 rounded-xl overflow-hidden" data-type="${p.property_type}" data-idx="${idx}">
      <div class="w-full flex items-center justify-between px-4 py-3.5 hover:bg-gray-50 transition-colors cursor-pointer" onclick="_toggleHpAccordion(this)">
        <div class="flex items-center gap-3">
          <span class="text-base">${icon}</span>
          <div class="text-left">
            <span class="text-sm font-bold text-gray-800">${title}</span>
            <p class="text-[11px] text-gray-400">${p.address || subtitle}</p>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <button type="button" onclick="event.stopPropagation(); _removeHouseProperty(${idx})" class="text-gray-300 hover:text-red-500 text-xs p-1" title="Remove">✕</button>
          <svg class="sal-chev w-4 h-4 text-gray-400 transition-transform" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"/></svg>
        </div>
      </div>
      <div class="sal-accordion-body hidden px-4 pb-4">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
          <div><label class="tax-label">Property Address</label><input data-field="address" type="text" placeholder="Address" class="tax-input" value="${esc(p.address || '')}"></div>
          <div><label class="tax-label">Your Ownership %</label><input data-field="ownership_pct" type="text" placeholder="100" class="tax-input" value="${p.ownership_pct || 100}"></div>
          ${isSelf ? `
          <div><label class="tax-label">Co-owner Name</label><input data-field="coowner" type="text" placeholder="Name (if co-owned)" class="tax-input" value="${esc(p.coowner || '')}"></div>
          <div><label class="tax-label">Co-owner PAN</label><input data-field="coowner_pan" type="text" placeholder="PAN" class="tax-input" value="${esc(p.coowner_pan || '')}"></div>
          ` : `
          <div><label class="tax-label">Tenant Name</label><input data-field="tenant" type="text" placeholder="Tenant" class="tax-input" value="${esc(p.tenant || '')}"></div>
          <div><label class="tax-label">Tenant PAN</label><input data-field="tenant_pan" type="text" placeholder="PAN" class="tax-input" value="${esc(p.tenant_pan || '')}"></div>
          <div><label class="tax-label">Annual Rent Received</label><input data-field="annual_rent" type="text" placeholder="₹" class="tax-input" value="${p.annual_rent ? _fmtInr(p.annual_rent) : ''}"></div>
          <div><label class="tax-label">Municipal Tax Paid</label><input data-field="municipal_tax" type="text" placeholder="₹" class="tax-input" value="${p.municipal_tax ? _fmtInr(p.municipal_tax) : ''}"></div>
          `}
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
          <div><label class="tax-label">Home Loan Interest (Sec 24b)</label><input data-field="loan_interest" type="text" placeholder="₹${isSelf ? ' (max ₹2L)' : ' (no cap)'}" class="tax-input" value="${p.loan_interest ? _fmtInr(p.loan_interest) : ''}"></div>
          <div><label class="tax-label">Pre-construction Interest</label><input data-field="pre_construction_interest" type="text" placeholder="₹ (1/5th per year)" class="tax-input" value="${p.pre_construction_interest ? _fmtInr(p.pre_construction_interest) : ''}"></div>
          <div><label class="tax-label">Lender Name</label><input data-field="lender_name" type="text" placeholder="Bank / HFC" class="tax-input" value="${esc(p.lender_name || '')}"></div>
          <div><label class="tax-label">Lender PAN</label><input data-field="lender_pan" type="text" placeholder="Required if interest > ₹50K" class="tax-input" value="${esc(p.lender_pan || '')}"></div>
          ${isSelf ? `<div><label class="tax-label">Loan Start Date</label><input data-field="loan_date" type="date" class="tax-input" value="${esc(p.loan_date || '')}"></div>` : ''}
        </div>
        <p class="text-[10px] text-gray-400">${isSelf
          ? 'Annual value = ₹0. Interest deduction capped at ₹2,00,000 (₹30,000 if loan before April 1999).'
          : 'Net = Rent − Municipal Tax − 30% Std Deduction − Loan Interest. No cap on interest.'}</p>
      </div>
    </div>`;
  });

  list.innerHTML = html;
}

function _syncHouseSummaryFromDetail() {
  _collectHousePropertiesFromDOM();
  let totalRent = 0, totalInterest = 0, netIncome = 0;
  _houseProperties.forEach(p => {
    const interest = (p.loan_interest || 0) + ((p.pre_construction_interest || 0) / 5);
    totalInterest += interest;
    if (p.property_type === 'let_out') {
      totalRent += (p.annual_rent || 0);
      const nav = Math.max(0, (p.annual_rent || 0) - (p.municipal_tax || 0));
      netIncome += nav - (nav * 0.3) - interest;
    } else {
      netIncome += -Math.min(interest, 200000);
    }
  });

  const sRental = $('house-s-rental');
  if (sRental) sRental.textContent = totalRent ? _inr(totalRent) : '—';
  const sInterest = $('house-s-interest');
  if (sInterest) sInterest.textContent = totalInterest ? _inr(Math.round(totalInterest)) : '—';
  const sNet = $('house-s-net');
  if (sNet) sNet.textContent = _houseProperties.length ? _inr(Math.round(netIncome)) : '—';
  const totalEl = $('house-summary-amount');
  if (totalEl) totalEl.textContent = _houseProperties.length ? _inr(Math.round(netIncome)) : '';
}

function _updateHouseAccordionSummaries() {
  // No-op — summaries are on the property cards themselves
}

// --- Dividend Detail Modal ---

function openDividendDetail() {
  const modal = $('dividend-detail-modal');
  if (modal) {
    modal.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  }
  if (typeof trackEvent === 'function') trackEvent('dividend_detail_opened');
}

function closeDividendDetail() {
  const modal = $('dividend-detail-modal');
  if (modal) {
    modal.classList.add('hidden');
    document.body.style.overflow = '';
  }
}

function saveDividendDetailAndClose() {
  saveAllInputs();
  closeDividendDetail();
  // Update summary tiles
  const total = _numVal('tax-m-dividend');
  const sTotal = $('dividends-s-total');
  if (sTotal) sTotal.textContent = total ? _inr(total) : '—';
  const totalEl = $('dividends-summary-amount');
  if (totalEl) totalEl.textContent = total ? _inr(total) : '';
}

// --- Deductions Detail Modal ---

function openDeductionsDetail() {
  const modal = $('deductions-detail-modal');
  if (modal) { modal.classList.remove('hidden'); document.body.style.overflow = 'hidden'; }
  if (typeof trackEvent === 'function') trackEvent('deductions_detail_opened');
}

function closeDeductionsDetail() {
  const modal = $('deductions-detail-modal');
  if (modal) { modal.classList.add('hidden'); document.body.style.overflow = ''; }
}

function saveDeductionsDetailAndClose() {
  saveAllInputs();
  closeDeductionsDetail();
  _syncDeductionsSummary();
}

function _syncDeductionsSummary() {
  const c80c = _numVal('tax-f-epf') + _numVal('tax-f-ppf') + _numVal('tax-f-elss') +
    _numVal('tax-f-lic') + _numVal('tax-f-hlp') + _numVal('tax-f-tuition') +
    _numVal('tax-f-nsc') + _numVal('tax-f-tax-saver-fd') + _numVal('tax-f-sukanya');
  const nps = _numVal('tax-f-nps') + _numVal('tax-f-employer-nps');
  const d80d = _numVal('tax-f-80d-self') + _numVal('tax-f-80d-parents') + _numVal('tax-f-80d-checkup');
  const total = Math.min(c80c, 150000) + nps + d80d +
    _numVal('tax-f-80e') + _numVal('tax-f-80eeb') +
    _numVal('tax-f-80g-100') + _numVal('tax-f-80g-50') * 0.5 +
    _numVal('tax-f-80dd') + _numVal('tax-f-80u') + _numVal('tax-f-80ddb');

  const s80c = $('ded-s-80c');
  if (s80c) s80c.textContent = c80c ? `₹${Math.min(c80c, 150000).toLocaleString('en-IN')}` : '—';
  const sNps = $('ded-s-nps');
  if (sNps) sNps.textContent = nps ? _inr(nps) : '—';
  const s80d = $('ded-s-80d');
  if (s80d) s80d.textContent = d80d ? _inr(d80d) : '—';
  const sTotal = $('ded-s-total');
  if (sTotal) sTotal.textContent = total ? _inr(Math.round(total)) : '—';
}

// --- Taxes Paid Detail Modal ---

function openTaxesPaidDetail() {
  const modal = $('taxes-paid-detail-modal');
  if (modal) { modal.classList.remove('hidden'); document.body.style.overflow = 'hidden'; }
  if (typeof trackEvent === 'function') trackEvent('taxes_paid_detail_opened');
}

function closeTaxesPaidDetail() {
  const modal = $('taxes-paid-detail-modal');
  if (modal) { modal.classList.add('hidden'); document.body.style.overflow = ''; }
}

function saveTaxesPaidDetailAndClose() {
  saveAllInputs();
  closeTaxesPaidDetail();
  _syncTaxesPaidSummary();
}

function _syncTaxesPaidSummary() {
  const salary = _numVal('tax-f-tds-deposited');
  const nonSalary = _numVal('tax-f-tds-non-salary') + _numVal('tax-f-tcs');
  const total = salary + nonSalary + _numVal('tax-f-advance-tax') + _numVal('tax-f-self-assessment-tax');

  const sSal = $('tds-s-salary');
  if (sSal) sSal.textContent = salary ? _inr(salary) : '—';
  const sOther = $('tds-s-other');
  if (sOther) sOther.textContent = nonSalary ? _inr(nonSalary) : '—';
  const sTotal = $('tds-s-total');
  if (sTotal) sTotal.textContent = total ? _inr(total) : '—';
}

function saveSalaryDetailAndClose() {
  // Save all salary fields to backend
  saveAllInputs();
  closeSalaryDetail();
  // Update summary tiles from the detail fields
  _syncSalarySummaryFromDetail();
}

// --- Income Card Confirmation (triggers Arth verification) ---

const _incomeVerifyPrompts = {
  salary: "Please verify my salary income for ITR filing — gross salary, standard deduction, and TDS on salary. " +
    "Let me know if anything looks off, and confirm this section once done.",
  interest: "Please verify my interest income for ITR filing — savings, FD, and RD interest. " +
    "Let me know if anything looks off, and confirm this section once done.",
  capgains: "Please verify my capital gains for ITR filing — STCG, LTCG, and holding periods. " +
    "Let me know if anything looks off, and confirm this section once done.",
  other: "Please verify my other income for ITR filing — dividends, gifts, and miscellaneous. " +
    "Let me know if anything looks off, and confirm this section once done.",
  dividends: "Please verify my dividend income for ITR filing. " +
    "Let me know if anything looks off, and confirm this section once done.",
  crypto: "Please verify my crypto/VDA income for ITR filing — cost of acquisition, transfers, and TDS. " +
    "Let me know if anything looks off, and confirm this section once done.",
  freelance: "Please verify my freelance/side income for ITR filing — gross receipts and presumptive treatment. " +
    "Let me know if anything looks off, and confirm this section once done.",
  winnings: "Please verify my gaming/lottery winnings for ITR filing. " +
    "Let me know if anything looks off, and confirm this section once done.",
  house: "Please verify my house property details for ITR filing — rental income, loan interest, and ownership. " +
    "Let me know if anything looks off, and confirm this section once done.",
  deductions: "Please verify my tax saving deductions for ITR filing — 80C, NPS, 80D, and other Chapter VI-A claims. " +
    "Let me know if anything looks off, and confirm this section once done.",
  tds: "Please verify my taxes paid for ITR filing — salary TDS, non-salary TDS, and advance tax. " +
    "Let me know if anything looks off, and confirm this section once done.",
};

function confirmIncomeCard(cardId) {
  const btn = $(`confirm-income-${cardId}`);

  // Visual feedback — mark as verifying
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '⏳ Verifying with Arth...';
    btn.classList.remove('border-emerald-500', 'text-emerald-600', 'hover:bg-emerald-50');
    btn.classList.add('border-blue-300', 'text-blue-500', 'bg-blue-50');
  }

  // Mark badge as in-progress
  _setBadge(cardId, 'Verifying', 'badge-autofilled');

  // Open chat with verification prompt — always start a fresh conversation
  // so it routes to the correct agent (Arth with tax tools), not a stale session.
  const prompt = _incomeVerifyPrompts[cardId] || `Please verify my ${cardId} income details for ITR filing.`;
  newConversationAndChat(prompt);

  if (typeof trackEvent === 'function') trackEvent('income_verify_requested', { card: cardId });

  // Start 30s fallback timer — if agent hasn't confirmed, reveal the manual confirm button
  if (_verifyTimers[cardId]) clearTimeout(_verifyTimers[cardId]);
  _verifyTimers[cardId] = setTimeout(() => {
    const manualBtn = $(`manual-confirm-${cardId}`);
    if (manualBtn && btn && btn.disabled) manualBtn.classList.remove('hidden');
  }, 30000);
}

function _syncSalarySummaryFromDetail() {
  const gross = $('tax-f-gross-salary');
  const perq = $('tax-f-perquisites');
  const hra = $('tax-f-hra-exemption');
  const lta = $('tax-f-lta-exemption');
  const otherExempt = $('tax-f-other-exempt');

  if (gross && gross.value) {
    const el = $('salary-s-gross');
    if (el) el.textContent = _fmtInr(gross.value);
  }
  if (perq && perq.value) {
    const el = $('salary-s-perq');
    if (el) el.textContent = _fmtInr(perq.value);
  }
  // Exemptions total = HRA + LTA + Other
  const hraVal = hra ? parseInt(String(hra.value).replace(/[^0-9]/g, '')) || 0 : 0;
  const ltaVal = lta ? parseInt(String(lta.value).replace(/[^0-9]/g, '')) || 0 : 0;
  const otherVal = otherExempt ? parseInt(String(otherExempt.value).replace(/[^0-9]/g, '')) || 0 : 0;
  const exemptTotal = hraVal + ltaVal + otherVal;
  if (exemptTotal > 0) {
    const el = $('salary-s-exempt');
    if (el) el.textContent = _inr(exemptTotal);
  }
}

function _renderSalaryBreakup(breakup) {
  const container = $('salary-breakup-table');
  if (!container || !breakup || breakup.length === 0) return;

  // Component name mapping for cleaner display
  const nameMap = {
    'ANN_BASIC': 'Basic Pay',
    'ANN_HRA': 'House Rent Allowance',
    'ANN_CON': 'Conveyance',
    'ANN_SPL': 'Special Allowance',
    'ANN_NPS': 'NPS (Employer 80CCD)',
    'ANNMEAL': 'Meal Allowance',
    'MED': 'Medical',
    'LTA': 'Leave Travel Allowance',
    'TRANSPORT': 'Transport',
  };

  const total = breakup.reduce((sum, c) => sum + (c.amount || 0), 0);

  let html = '<div class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5" id="salary-breakup-rows">';
  breakup.forEach((comp, idx) => {
    const label = nameMap[comp.component] || comp.component;
    html += `<div class="flex items-center justify-between py-1 border-b border-gray-100 salary-breakup-row" data-idx="${idx}">
      <input type="text" value="${esc(label)}" class="text-xs text-gray-600 bg-transparent border-0 p-0 w-[55%] focus:outline-none focus:bg-white focus:border-b focus:border-blue-300 salary-breakup-label" data-idx="${idx}">
      <input type="text" value="${_inrRaw(comp.amount)}" class="text-xs font-semibold text-gray-800 bg-transparent border-0 p-0 w-[35%] text-right focus:outline-none focus:bg-white focus:border-b focus:border-blue-300 salary-breakup-amt" data-idx="${idx}">
      <button onclick="_removeSalaryBreakupRow(this)" class="text-gray-300 hover:text-red-500 text-xs ml-1 leading-none" title="Remove">✕</button>
    </div>`;
  });
  html += '</div>';
  html += `<div class="flex justify-between pt-2 mt-2 border-t border-gray-300">
    <span class="text-xs font-bold text-gray-700">Total (Sec 17(1))</span>
    <span id="salary-breakup-total" class="text-xs font-bold text-gray-900">${_inr(total)}</span>
  </div>`;
  html += `<button type="button" onclick="_addSalaryBreakupRow()" class="mt-2 text-xs font-semibold text-blue-600 hover:text-blue-800">+ Add component</button>`;

  container.innerHTML = html;

  // Attach change listeners for total recalculation
  container.querySelectorAll('.salary-breakup-amt').forEach(inp => {
    inp.addEventListener('input', _recalcBreakupTotal);
  });
}

function _inrRaw(val) {
  // Return formatted number without ₹ prefix, for editable inputs
  if (!val && val !== 0) return '';
  return Number(val).toLocaleString('en-IN');
}

function _recalcBreakupTotal() {
  const rows = document.querySelectorAll('.salary-breakup-amt');
  let total = 0;
  rows.forEach(inp => {
    const num = Number(inp.value.replace(/[^0-9.-]/g, ''));
    if (!isNaN(num)) total += num;
  });
  const el = $('salary-breakup-total');
  if (el) el.textContent = _inr(total);
}

function _addSalaryBreakupRow() {
  let container = $('salary-breakup-rows');
  if (!container) {
    // Bootstrap the editable structure if no breakup was pre-rendered
    const table = $('salary-breakup-table');
    if (!table) return;
    table.innerHTML = `
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5" id="salary-breakup-rows"></div>
      <div class="flex justify-between pt-2 mt-2 border-t border-gray-300">
        <span class="text-xs font-bold text-gray-700">Total (Sec 17(1))</span>
        <span id="salary-breakup-total" class="text-xs font-bold text-gray-900">₹0</span>
      </div>
      <button type="button" onclick="_addSalaryBreakupRow()" class="mt-2 text-xs font-semibold text-blue-600 hover:text-blue-800">+ Add component</button>
    `;
    container = $('salary-breakup-rows');
  }
  const idx = container.querySelectorAll('.salary-breakup-row').length;
  const row = document.createElement('div');
  row.className = 'flex items-center justify-between py-1 border-b border-gray-100 salary-breakup-row';
  row.dataset.idx = idx;
  row.innerHTML = `
    <input type="text" value="" placeholder="Component name" class="text-xs text-gray-600 bg-transparent border-0 p-0 w-[55%] focus:outline-none focus:bg-white focus:border-b focus:border-blue-300 salary-breakup-label" data-idx="${idx}">
    <input type="text" value="" placeholder="₹ Amount" class="text-xs font-semibold text-gray-800 bg-transparent border-0 p-0 w-[35%] text-right focus:outline-none focus:bg-white focus:border-b focus:border-blue-300 salary-breakup-amt" data-idx="${idx}">
    <button onclick="_removeSalaryBreakupRow(this)" class="text-gray-300 hover:text-red-500 text-xs ml-1 leading-none" title="Remove">✕</button>
  `;
  container.appendChild(row);
  row.querySelector('.salary-breakup-label').focus();
  row.querySelector('.salary-breakup-amt').addEventListener('input', _recalcBreakupTotal);
}

function _removeSalaryBreakupRow(btn) {
  const row = btn.closest('.salary-breakup-row');
  if (row) row.remove();
  _recalcBreakupTotal();
}

function _renderDetailTable(containerId, col1, col2, rows) {
  const container = $(containerId);
  if (!container || !rows || rows.length === 0) return;
  const html = `
    <button onclick="this.nextElementSibling.classList.toggle('hidden');this.querySelector('span').textContent=this.nextElementSibling.classList.contains('hidden')?'Show ${rows.length} entries ▸':'Hide details ▾'" class="text-xs font-semibold text-blue-600 hover:text-blue-800 mb-2">
      <span>Show ${rows.length} entries ▸</span>
    </button>
    <div class="hidden overflow-x-auto">
      <table class="w-full text-xs border-collapse">
        <thead><tr class="border-b border-gray-200"><th class="text-left py-1.5 px-2 font-semibold text-gray-500">${esc(col1)}</th><th class="text-right py-1.5 px-2 font-semibold text-gray-500">${esc(col2)}</th></tr></thead>
        <tbody>${rows.map(r => `<tr class="border-b border-gray-100"><td class="py-1.5 px-2 text-gray-700">${esc(r[0])}</td><td class="text-right py-1.5 px-2 text-gray-800 font-medium">${esc(r[1])}</td></tr>`).join('')}</tbody>
      </table>
    </div>`;
  container.innerHTML = html;
  container.classList.remove('hidden');
}

function _renderReconciliationFlags(flags) {
  // Remove previous flags
  document.querySelectorAll('.reconciliation-flag').forEach(el => el.remove());

  flags.forEach(flag => {
    const card = $(`card-${flag.card}`);
    if (!card) return;

    const div = document.createElement('div');
    div.className = 'reconciliation-flag mt-3';

    const colorMap = {
      warning: 'bg-amber-50 border-amber-300 text-amber-800',
      info: 'bg-blue-50 border-blue-300 text-blue-800',
      error: 'bg-red-50 border-red-300 text-red-800',
    };
    const iconMap = { warning: '⚠️', info: 'ℹ️', error: '🚨' };

    const askArthBtn = flag.severity === 'warning'
      ? `<button onclick="newConversationAndChat('${esc(flag.askArth || flag.message)}')" class="mt-2 text-xs font-bold text-amber-700 hover:text-amber-900 underline underline-offset-2">→ Ask Arth to reconcile</button>`
      : '';

    div.innerHTML = `
      <div class="px-4 py-3 rounded-lg border text-xs leading-relaxed ${colorMap[flag.severity] || colorMap.info}">
        <div class="flex items-start gap-2">
          <span class="shrink-0 mt-0.5">${iconMap[flag.severity] || 'ℹ️'}</span>
          <span>${esc(flag.message)}</span>
        </div>
        ${askArthBtn}
      </div>`;

    // Insert after the card-body (inside the card, after expandable content)
    const body = card.querySelector('.card-body');
    if (body) {
      body.appendChild(div);
    } else {
      card.appendChild(div);
    }
  });
}

// --- Card confirmation state management ---
// States: pending → autofilled → confirmed
function _setBadge(cardId, text, cls) {
  const badge = $(`badge-${cardId}`);
  if (!badge) return;
  badge.textContent = text;
  badge.className = `px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full ${cls}`;
}

function _setCardAutoFilled(cardId) {
  _setBadge(cardId, 'Review', 'badge-autofilled');
  const btn = $(`confirm-btn-${cardId}`);
  if (btn) btn.classList.remove('hidden');
}

// Show confirm button when user manually fills any field in a card
function _showConfirmIfCardHasData(fieldId) {
  const fieldToCard = {
    'pi-first-name': 'identity', 'pi-middle-name': 'identity', 'pi-last-name': 'identity',
    'pi-pan': 'identity', 'pi-aadhaar': 'identity', 'pi-dob': 'identity',
    'pi-address': 'address', 'pi-city': 'address', 'pi-pin': 'address',
    'pi-state': 'address', 'pi-mobile': 'address', 'pi-email': 'address',
    'pi-bank-name': 'bank', 'pi-bank-acct': 'bank', 'pi-bank-ifsc': 'bank', 'pi-bank-type': 'bank',
  };
  const cardId = fieldToCard[fieldId];
  if (!cardId) return;
  // If the card is already confirmed, don't re-show the button
  const badge = $(`badge-${cardId}`);
  if (badge && badge.textContent.trim().toLowerCase() === 'confirmed') return;
  // Check if any field in this card has a value
  const cardFields = {
    identity: ['pi-first-name', 'pi-last-name', 'pi-pan', 'pi-aadhaar', 'pi-dob'],
    address: ['pi-address', 'pi-city', 'pi-pin', 'pi-state', 'pi-mobile', 'pi-email'],
    bank: ['pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc'],
  };
  const hasData = (cardFields[cardId] || []).some(id => {
    const el = $(id);
    return el && el.value.trim();
  });
  if (hasData) {
    const btn = $(`confirm-btn-${cardId}`);
    if (btn && btn.classList.contains('hidden')) {
      _setBadge(cardId, 'Review', 'badge-autofilled');
      btn.classList.remove('hidden');
    }
  }
}

function confirmCard(cardId) {
  // Validate all fields in the card first
  if (!_validateCard(cardId)) return;

  _setBadge(cardId, 'Confirmed', 'badge-done');
  const btn = $(`confirm-btn-${cardId}`);
  if (btn) btn.classList.add('hidden');
  // Persist confirmation to backend
  fetch('/tax/personal-info/2026-27', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm_section: cardId }),
  }).catch(() => {});
  savePersonalInfo();
  if (typeof trackEvent === 'function') trackEvent('card_confirmed', { card: cardId });
}

// Parse a full address string into city, PIN, state
function _parseAddressComponents(address) {
  if (!address) return {};
  const result = {};

  // Extract 6-digit PIN code
  const pinMatch = address.match(/\b(\d{6})\b/);
  if (pinMatch) result.pin = pinMatch[1];

  // Indian states/UTs — match against known list
  const states = [
    'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh',
    'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jharkhand', 'Karnataka',
    'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram',
    'Nagaland', 'Odisha', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu',
    'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand', 'West Bengal',
    'Delhi', 'New Delhi', 'Chandigarh', 'Puducherry', 'Jammu and Kashmir',
    'Ladakh', 'Andaman and Nicobar', 'Dadra and Nagar Haveli', 'Daman and Diu',
    'Lakshadweep',
  ];
  const addrLower = address.toLowerCase();
  for (const state of states) {
    if (addrLower.includes(state.toLowerCase())) {
      result.state = state;
      break;
    }
  }

  // Extract city: look for known major cities or the segment before state/PIN
  const cities = [
    'Mumbai', 'Delhi', 'Bangalore', 'Bengaluru', 'Hyderabad', 'Chennai',
    'Kolkata', 'Pune', 'Ahmedabad', 'Jaipur', 'Lucknow', 'Kanpur',
    'Nagpur', 'Indore', 'Thane', 'Bhopal', 'Visakhapatnam', 'Patna',
    'Vadodara', 'Ghaziabad', 'Ludhiana', 'Agra', 'Nashik', 'Faridabad',
    'Meerut', 'Rajkot', 'Varanasi', 'Srinagar', 'Aurangabad', 'Dhanbad',
    'Amritsar', 'Allahabad', 'Ranchi', 'Howrah', 'Coimbatore', 'Jabalpur',
    'Gwalior', 'Vijayawada', 'Jodhpur', 'Madurai', 'Raipur', 'Kochi',
    'Chandigarh', 'Dehradun', 'Mysore', 'Mysuru', 'Noida', 'Gurgaon',
    'Gurugram', 'Navi Mumbai', 'Trivandrum', 'Thiruvananthapuram', 'Mangalore',
    'Mangaluru', 'Bhubaneswar', 'Surat', 'Tiruchirappalli',
  ];
  for (const city of cities) {
    if (addrLower.includes(city.toLowerCase())) {
      result.city = city;
      break;
    }
  }

  return result;
}

function _applyAddressParsing(address) {
  const parsed = _parseAddressComponents(address);
  if (parsed.pin) _setIfEmpty('pi-pin', parsed.pin);
  if (parsed.state) _setIfEmpty('pi-state', parsed.state);
  if (parsed.city) _setIfEmpty('pi-city', parsed.city);

  // Clean the address field: remove PIN, state, city that were extracted
  const addrEl = $('pi-address');
  if (addrEl && (parsed.pin || parsed.state || parsed.city)) {
    let cleaned = address;
    // Remove PIN code (with optional preceding dash/hyphen and spaces)
    if (parsed.pin) cleaned = cleaned.replace(new RegExp('\\s*[-–]?\\s*' + parsed.pin + '\\b'), '');
    // Remove state name
    if (parsed.state) cleaned = cleaned.replace(new RegExp(',?\\s*' + parsed.state.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*', 'i'), ' ');
    // Remove city name (only if it's at the end or followed by comma/state/PIN)
    if (parsed.city) cleaned = cleaned.replace(new RegExp(',?\\s*' + parsed.city.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*(?=[,\\-]|$)', 'i'), ' ');
    // Clean up trailing/leading commas, dashes, extra spaces
    cleaned = cleaned.replace(/[,\-\s]+$/, '').replace(/^[,\-\s]+/, '').replace(/,\s*,/g, ',').replace(/\s{2,}/g, ' ').trim();
    if (cleaned !== address) addrEl.value = cleaned;
  }
}

// Helper: set field value only if currently empty
function _setIfEmpty(id, val) {
  const el = $(id);
  if (el && !el.value && val) el.value = val;
}

// --- Save All Inputs ---
async function saveAllInputs() {
  const body = {};
  const fields = {
    // Salary
    employer_name: 'tax-f-employer-name', employer_tan: 'tax-f-employer-tan',
    employer_address: 'tax-f-employer-address', employer_city: 'tax-f-employer-city',
    employer_state: 'tax-f-employer-state', employer_pin_code: 'tax-f-employer-pin',
    gross_salary: 'tax-f-gross-salary', perquisites: 'tax-f-perquisites',
    profits_in_lieu: 'tax-f-profits-lieu',
    hra_exemption: 'tax-f-hra-exemption', lta_exemption: 'tax-f-lta-exemption',
    other_exemptions: 'tax-f-other-exempt',
    standard_deduction: 'tax-f-standard-deduction',
    professional_tax: 'tax-f-professional-tax', entertainment_allowance: 'tax-f-entertainment',
    tds_deposited: 'tax-f-tds-deposited', tds_non_salary: 'tax-f-tds-non-salary',
    tcs: 'tax-f-tcs',
    advance_tax_paid: 'tax-f-advance-tax', self_assessment_tax_paid: 'tax-f-self-assessment-tax',
    // Interest Income
    savings_interest: 'tax-m-savings-interest', po_savings_interest: 'tax-m-po-savings-interest',
    fd_interest: 'tax-m-fd-interest', rd_interest: 'tax-m-rd-interest',
    p2p_interest: 'tax-m-p2p-interest', bond_interest: 'tax-m-bond-interest',
    epf_interest: 'tax-m-epf-interest', refund_interest: 'tax-m-refund-interest',
    other_interest: 'tax-m-other-interest',
    // Capital Gains
    equity_stcg: 'tax-m-equity-stcg', equity_ltcg: 'tax-m-equity-ltcg',
    mf_stcg: 'tax-m-mf-stcg', mf_ltcg: 'tax-m-mf-ltcg',
    debt_stcg: 'tax-m-debt-stcg', debt_ltcg: 'tax-m-debt-ltcg',
    fno_profit: 'tax-m-fno-profit', fno_turnover: 'tax-m-fno-turnover',
    rsu_sale: 'tax-m-rsu-sale', rsu_cost: 'tax-m-rsu-cost',
    property_sale: 'tax-m-prop-sale', property_cost: 'tax-m-prop-cost',
    property_improvement: 'tax-m-prop-improve', property_year: 'tax-m-prop-year',
    gold_sale: 'tax-m-gold-sale', gold_cost: 'tax-m-gold-cost', gold_year: 'tax-m-gold-year',
    // Other Income
    dividend_income: 'tax-m-dividend',
    crypto_sale: 'tax-m-crypto-sale', crypto_cost: 'tax-m-crypto-cost',
    freelance_receipts: 'tax-m-freelance-receipts', freelance_expenses: 'tax-m-freelance-expenses',
    winnings: 'tax-m-winnings',
    other_sources: 'tax-m-other-sources',
    // Deductions (Chapter VI-A)
    epf_contribution: 'tax-f-epf', ppf_contribution: 'tax-f-ppf',
    elss_investment: 'tax-f-elss', life_insurance: 'tax-f-lic',
    home_loan_principal: 'tax-f-hlp', nps_additional: 'tax-f-nps',
    employer_nps: 'tax-f-employer-nps',
    tuition_fees: 'tax-f-tuition', nsc: 'tax-f-nsc',
    tax_saver_fd: 'tax-f-tax-saver-fd', sukanya_samriddhi: 'tax-f-sukanya',
    self_premium: 'tax-f-80d-self', parents_premium: 'tax-f-80d-parents',
    preventive_health: 'tax-f-80d-checkup',
    education_loan_interest: 'tax-f-80e', ev_loan_interest: 'tax-f-80eeb',
    donations_100_pct: 'tax-f-80g-100', donations_50_pct: 'tax-f-80g-50',
    rent_80gg: 'tax-f-80gg-rent', rent_80gg_months: 'tax-f-80gg-months',
    disability_dependent: 'tax-f-80dd', disability_self: 'tax-f-80u',
    specified_disease: 'tax-f-80ddb',
  };
  const stringFields = ['employer_name', 'employer_tan', 'property_year', 'gold_year'];
  for (const [f, id] of Object.entries(fields)) {
    const el = $(id);
    if (!el || !el.value) continue;
    if (stringFields.includes(f)) {
      if (el.value.trim()) body[f] = el.value.trim();
    } else {
      const n = parseFloat(el.value.replace(/[^0-9]/g, ''));
      if (n > 0) body[f] = n;
    }
  }
  // RSU holding period (radio button)
  const rsuLtcgRadio = $('tax-m-rsu-ltcg');
  if (rsuLtcgRadio) body.rsu_is_ltcg = rsuLtcgRadio.checked;
  if (Object.keys(body).length > 0) {
    await fetch('/tax/manual-input/2026-27', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).catch(() => {});
  }
  // Also save personal info
  await savePersonalInfo();
}

async function savePersonalInfo() {
  const piBody = {};
  const piFields = {
    first_name: 'pi-first-name', middle_name: 'pi-middle-name', last_name: 'pi-last-name',
    pan: 'pi-pan', aadhaar: 'pi-aadhaar',
    dob: 'pi-dob', mobile: 'pi-mobile', email: 'pi-email',
    address: 'pi-address', city: 'pi-city', state: 'pi-state',
    pin_code: 'pi-pin', bank_name: 'pi-bank-name',
    bank_account: 'pi-bank-acct', bank_ifsc: 'pi-bank-ifsc',
  };
  for (const [f, id] of Object.entries(piFields)) {
    const el = $(id);
    if (el && el.value.trim()) {
      // Strip spaces from Aadhaar — store as pure 12 digits
      if (f === 'aadhaar') {
        const digits = el.value.replace(/[^0-9]/g, '');
        if (digits.length === 12) piBody[f] = digits;
      } else {
        piBody[f] = el.value.trim();
      }
    }
  }
  // Compose legacy name field for backward compat
  const fn = piBody.first_name || '';
  const mn = piBody.middle_name || '';
  const ln = piBody.last_name || '';
  piBody.name = [fn, mn, ln].filter(Boolean).join(' ');

  // Bank type from select
  const bankType = $('pi-bank-type');
  if (bankType && bankType.value) piBody.bank_type = bankType.value.toLowerCase();

  if (Object.keys(piBody).length > 0) {
    await fetch('/tax/personal-info/2026-27', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(piBody),
    }).catch(() => {});
  }
}

// --- Auto-save personal info on blur (debounced) ---
let _piSaveTimer = null;
function _schedulePersonalInfoSave() {
  if (_piSaveTimer) clearTimeout(_piSaveTimer);
  _piSaveTimer = setTimeout(() => {
    // Only save if all fields with values pass validation
    const allIds = [
      'pi-first-name', 'pi-last-name', 'pi-pan', 'pi-aadhaar', 'pi-dob', 'pi-mobile', 'pi-email',
      'pi-address', 'pi-city', 'pi-state', 'pi-pin',
      'pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc',
    ];
    const allValid = allIds.every(id => _validateField(id));
    if (allValid) savePersonalInfo();
  }, 600);
}

function initPersonalInfoAutoSave() {
  const ids = [
    'pi-first-name', 'pi-last-name', 'pi-pan', 'pi-aadhaar', 'pi-dob', 'pi-mobile', 'pi-email',
    'pi-address', 'pi-city', 'pi-state', 'pi-pin',
    'pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc', 'pi-bank-type',
  ];
  ids.forEach(id => {
    const el = $(id);
    if (el) {
      el.addEventListener('blur', () => {
        _validateField(id);
        _schedulePersonalInfoSave();
        _showConfirmIfCardHasData(id);
      });
    }
  });
  // For select elements, also listen to change
  const sel = $('pi-bank-type');
  if (sel) sel.addEventListener('change', _schedulePersonalInfoSave);

  // When address field loses focus, try to parse city/PIN/state from it
  const addrField = $('pi-address');
  if (addrField) {
    addrField.addEventListener('blur', () => {
      if (addrField.value) _applyAddressParsing(addrField.value);
    });
  }

  // Aadhaar: format as XXXX XXXX XXXX on input
  const aadhaarField = $('pi-aadhaar');
  if (aadhaarField) {
    aadhaarField.addEventListener('input', (e) => {
      let digits = e.target.value.replace(/[^0-9]/g, '').slice(0, 12);
      let formatted = '';
      if (digits.length <= 4) formatted = digits;
      else if (digits.length <= 8) formatted = digits.slice(0, 4) + ' ' + digits.slice(4);
      else formatted = digits.slice(0, 4) + ' ' + digits.slice(4, 8) + ' ' + digits.slice(8);
      e.target.value = formatted;
      // Hide hint and error while typing
      const hint = $('pi-aadhaar-hint');
      if (hint) hint.classList.add('hidden');
      const err = $('pi-aadhaar-error');
      if (err) err.classList.add('hidden');
    });
  }

  // PIN code: only allow digits
  const pinField = $('pi-pin');
  if (pinField) {
    pinField.addEventListener('input', (e) => {
      e.target.value = e.target.value.replace(/[^0-9]/g, '').slice(0, 6);
    });
  }

  // Mobile: only allow digits
  const mobileField = $('pi-mobile');
  if (mobileField) {
    mobileField.addEventListener('input', (e) => {
      e.target.value = e.target.value.replace(/[^0-9]/g, '').slice(0, 10);
    });
  }

  // Bank account: only allow digits
  const acctField = $('pi-bank-acct');
  if (acctField) {
    acctField.addEventListener('input', (e) => {
      e.target.value = e.target.value.replace(/[^0-9]/g, '').slice(0, 18);
    });
  }
}

function _validateAadhaar() {
  const el = $('pi-aadhaar');
  const errEl = $('pi-aadhaar-error');
  if (!el || !errEl) return true;
  const digits = el.value.replace(/[^0-9]/g, '');
  if (digits.length === 0) { errEl.classList.add('hidden'); return true; }
  if (digits.length === 12) { errEl.classList.add('hidden'); return true; }
  errEl.classList.remove('hidden');
  return false;
}

// --- Field validation (all personal info) ---
function _showError(id, show) {
  const el = $(`${id}-error`);
  if (el) { if (show) el.classList.remove('hidden'); else el.classList.add('hidden'); }
}

function _validateField(id) {
  const el = $(id);
  if (!el) return true;
  const val = el.value.trim();

  switch (id) {
    case 'pi-first-name':
    case 'pi-last-name': {
      const nameValid = val.length >= 1;
      _showError(id, val.length > 0 && !nameValid);
      return nameValid || val.length === 0;
    }

    case 'pi-pan': {
      if (!val) { _showError(id, false); return true; }
      // PAN format: 5 letters + 4 digits + 1 letter
      const panValid = /^[A-Z]{5}\d{4}[A-Z]$/.test(val.toUpperCase());
      _showError(id, !panValid);
      return panValid;
    }

    case 'pi-aadhaar':
      return _validateAadhaar();

    case 'pi-dob': {
      if (!val) { _showError(id, false); return true; }
      const date = new Date(val);
      const valid = !isNaN(date.getTime()) && date < new Date();
      _showError(id, !valid);
      return valid;
    }

    case 'pi-address':
      const addrValid = val.length >= 5;
      _showError(id, val.length > 0 && !addrValid);
      return addrValid || val.length === 0;

    case 'pi-city':
      const cityValid = val.length >= 2;
      _showError(id, val.length > 0 && !cityValid);
      return cityValid || val.length === 0;

    case 'pi-pin': {
      if (!val) { _showError(id, false); return true; }
      const pinValid = /^\d{6}$/.test(val);
      _showError(id, !pinValid);
      return pinValid;
    }

    case 'pi-state':
      const stateValid = val.length >= 2;
      _showError(id, val.length > 0 && !stateValid);
      return stateValid || val.length === 0;

    case 'pi-mobile': {
      if (!val) { _showError(id, false); return true; }
      const digits = val.replace(/[^0-9]/g, '');
      const mobileValid = digits.length === 10;
      _showError(id, !mobileValid);
      return mobileValid;
    }

    case 'pi-email': {
      if (!val) { _showError(id, false); return true; }
      const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val);
      _showError(id, !emailValid);
      return emailValid;
    }

    case 'pi-bank-name':
      const bankValid = val.length >= 2;
      _showError(id, val.length > 0 && !bankValid);
      return bankValid || val.length === 0;

    case 'pi-bank-acct': {
      if (!val) { _showError(id, false); return true; }
      const digits = val.replace(/[^0-9]/g, '');
      const acctValid = digits.length >= 9 && digits.length <= 18;
      _showError(id, !acctValid);
      return acctValid;
    }

    case 'pi-bank-ifsc': {
      if (!val) { _showError(id, false); return true; }
      // IFSC: 4 letters + 0 + 6 alphanumeric
      const ifscValid = /^[A-Z]{4}0[A-Z0-9]{6}$/.test(val.toUpperCase());
      _showError(id, !ifscValid);
      return ifscValid;
    }

    default:
      return true;
  }
}

function _validateCard(cardId) {
  const cardFields = {
    identity: ['pi-first-name', 'pi-last-name', 'pi-pan', 'pi-aadhaar', 'pi-dob'],
    address: ['pi-address', 'pi-city', 'pi-pin', 'pi-state', 'pi-mobile', 'pi-email'],
    bank: ['pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc'],
  };
  // Fields that must not be empty when confirming a card
  const requiredFields = {
    identity: ['pi-first-name', 'pi-last-name', 'pi-pan', 'pi-aadhaar', 'pi-dob'],
    address: ['pi-address', 'pi-city', 'pi-pin', 'pi-state', 'pi-mobile', 'pi-email'],
    bank: ['pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc'],
  };
  const fields = cardFields[cardId] || [];
  const required = requiredFields[cardId] || [];
  let allValid = true;

  // Run format validation on all fields first
  for (const id of fields) {
    if (!_validateField(id)) allValid = false;
  }

  // Then check required fields are not empty (shows errors after format check)
  for (const id of required) {
    const el = $(id);
    if (!el) continue;
    const val = (id === 'pi-aadhaar') ? el.value.replace(/[^0-9]/g, '') : el.value.trim();
    if (!val) {
      _showError(id, true);
      allValid = false;
    }
  }

  return allValid;
}

function _setAadhaarHint(maskedAadhaar) {
  // Show masked Aadhaar from AIS as a hint below the field
  const hintEl = $('pi-aadhaar-hint');
  const inputEl = $('pi-aadhaar');
  if (!hintEl || !inputEl) return;
  // Only show hint if the field is empty (user hasn't entered full Aadhaar yet)
  if (!inputEl.value) {
    hintEl.textContent = `From AIS: ${maskedAadhaar} — enter full 12 digits`;
    hintEl.classList.remove('hidden');
  }
}

// --- Compute & Show Summary ---
async function computeAndShowSummary() {
  const btn = $('compute-btn') || $('compute-btn-disclosures');
  if (btn) { btn.disabled = true; btn.textContent = 'Computing...'; }
  await saveAllInputs();
  await saveForeignAssets();
  try {
    const res = await fetch('/tax/compute/2026-27', { method: 'POST' });
    if (res.ok) {
      switchTaxTab('summary');
      loadSummary();
    } else {
      const e = await res.json().catch(() => null);
      alert(e?.detail || 'Computation failed.');
    }
  } catch (e) {
    alert('Computation failed.');
    console.error(e);
  }
  if (btn) { btn.disabled = false; btn.textContent = 'Calculate Tax & View Summary →'; }
}

// --- Load Summary ---
async function loadSummary() {
  try {
    const res = await fetch('/tax/summary/2026-27');
    if (!res.ok) return;
    const d = await res.json();
    const s = d.summary;
    if (!s) return;
    renderRegime(s);
    renderValidation(s);
    updateDownloadBtn(s);
  } catch (e) { console.error(e); }
}

function renderRegime(s) {
  const c = s.computation || {};
  const o = c.old_regime || {}, n = c.new_regime || {}, rec = c.recommended_regime || '';
  if (!o.taxable_income && !n.taxable_income) return;

  // Sync regime toggle to current preferred/recommended regime
  const preferred = c.preferred_regime || null;
  ['auto', 'old', 'new'].forEach(r => {
    const btn = $(`regime-btn-${r}`);
    if (!btn) return;
    const active = preferred === null ? r === 'auto' : r === preferred;
    btn.className = `regime-toggle-btn px-3 py-1.5 rounded-lg transition-colors ${
      active ? 'bg-white shadow text-gray-800' : 'text-gray-500 hover:text-gray-700'
    }`;
  });

  // --- Recommendation Banner ---
  const itrForm = s.itr_form || null;
  if (rec) {
    const banner = $('tax-recommendation-banner');
    banner.classList.remove('hidden');
    $('tax-rec-regime-title').textContent = rec === 'new' ? 'New Tax Regime' : 'Old Tax Regime';
    $('tax-rec-savings').textContent = c.savings_from_recommendation ? _inr(c.savings_from_recommendation) : '₹0';

    // ITR Form
    if (itrForm) {
      $('tax-rec-itr-form').textContent = itrForm;
      $('tax-rec-itr-reason').textContent = _itrFormReason(itrForm, s);
    }

    // Effective tax rate from recommended regime
    const recComputation = rec === 'new' ? n : o;
    if (recComputation.effective_tax_rate) {
      $('tax-rec-effective-rate').textContent = `Effective Rate: ${(recComputation.effective_tax_rate * 100).toFixed(1)}%`;
    } else {
      $('tax-rec-effective-rate').textContent = 'Effective Rate: 0%';
    }

    // Recommendation reason (from compute endpoint)
    if (c.recommendation_reason) {
      $('tax-rec-reason-row').classList.remove('hidden');
      $('tax-rec-reason-text').textContent = '💡 ' + c.recommendation_reason;
    }
  }

  // --- Regime Cards ---
  $('tax-regime-cards').innerHTML = `
    <div class="relative bg-gray-50 rounded-xl p-6 border ${rec === 'old' ? 'border-emerald-300 ring-2 ring-emerald-100' : 'border-gray-200'}">
      ${rec === 'old' ? '<span class="absolute -top-2.5 left-4 px-3 py-0.5 bg-emerald-600 text-white text-[11px] font-bold rounded-full">Recommended</span>' : ''}
      <h4 class="text-base font-extrabold text-gray-900 mb-4">Old Regime</h4>
      <div class="space-y-3 text-sm">
        <div class="flex justify-between"><span class="text-gray-500">Taxable Income</span><span class="font-bold">${_inr(o.taxable_income)}</span></div>
        <div class="flex justify-between"><span class="text-gray-500">Tax</span><span class="font-bold">${_inr(o.total_tax_liability)}</span></div>
        <div class="flex justify-between"><span class="text-gray-500">TDS Paid</span><span class="font-bold">${_inr(o.tds_already_paid)}</span></div>
        <div class="flex justify-between border-t pt-3"><span class="font-bold">${(o.tax_refund_or_payable || 0) >= 0 ? 'Balance Payable' : 'Refund Due'}</span><span class="text-lg font-extrabold ${(o.tax_refund_or_payable || 0) >= 0 ? 'text-red-600' : 'text-emerald-600'}">${_inr(Math.abs(o.tax_refund_or_payable || 0))}</span></div>
      </div>
    </div>
    <div class="relative bg-gray-50 rounded-xl p-6 border ${rec === 'new' ? 'border-emerald-300 ring-2 ring-emerald-100' : 'border-gray-200'}">
      ${rec === 'new' ? '<span class="absolute -top-2.5 left-4 px-3 py-0.5 bg-emerald-600 text-white text-[11px] font-bold rounded-full">Recommended</span>' : ''}
      <h4 class="text-base font-extrabold text-gray-900 mb-4">New Regime</h4>
      <div class="space-y-3 text-sm">
        <div class="flex justify-between"><span class="text-gray-500">Taxable Income</span><span class="font-bold">${_inr(n.taxable_income)}</span></div>
        <div class="flex justify-between"><span class="text-gray-500">Tax</span><span class="font-bold">${_inr(n.total_tax_liability)}</span></div>
        <div class="flex justify-between"><span class="text-gray-500">TDS Paid</span><span class="font-bold">${_inr(n.tds_already_paid)}</span></div>
        <div class="flex justify-between border-t pt-3"><span class="font-bold">${(n.tax_refund_or_payable || 0) >= 0 ? 'Balance Payable' : 'Refund Due'}</span><span class="text-lg font-extrabold ${(n.tax_refund_or_payable || 0) >= 0 ? 'text-red-600' : 'text-emerald-600'}">${_inr(Math.abs(n.tax_refund_or_payable || 0))}</span></div>
      </div>
    </div>`;
  if (c.savings_from_recommendation) {
    $('tax-regime-recommendation').classList.remove('hidden');
    $('tax-regime-rec-text').textContent = `💡 ${rec === 'new' ? 'New' : 'Old'} Regime saves you ${_inr(c.savings_from_recommendation)}`;
  }
}

function _itrFormReason(itrForm, s) {
  if (itrForm === 'ITR-1') {
    return 'Salary + interest + dividends only, income ≤ ₹50L';
  }
  // ITR-2 — build reason from income types present
  const reasons = [];
  const income = s.income || {};
  const cg = income.capital_gains || {};
  if (cg.equity_stcg > 0 || cg.equity_ltcg > 0 || cg.mf_stcg > 0 || cg.mf_ltcg > 0) reasons.push('equity/MF capital gains');
  if (cg.property_ltcg > 0 || cg.property_stcg > 0) reasons.push('property sale');
  if (cg.fno_profit !== 0 || cg.fno_turnover > 0) reasons.push('F&O trading');
  if (cg.rsu_sale > 0) reasons.push('RSU/ESOP');
  if (cg.gold_sale > 0) reasons.push('gold sale');
  const crypto = income.crypto_income || {};
  if (crypto.sale_value > 0) reasons.push('crypto/VDA');
  const freelance = income.freelance_income || {};
  if (freelance.gross_receipts > 0) reasons.push('freelance income');
  const salary = income.salary || {};
  if (salary.gross_salary > 5000000) reasons.push('salary > ₹50L');
  if (reasons.length === 0) reasons.push('capital gains or special income');
  return 'Required because: ' + reasons.join(', ');
}

function renderValidation(s) {
  const e = s.validation_errors || [], w = s.validation_warnings || [];
  if (!e.length && !w.length) return;
  $('tax-validation-section').classList.remove('hidden');
  $('tax-validation-list').innerHTML = [
    ...e.map(m => `<div class="flex items-start gap-3 p-4 bg-red-50 border border-red-200 rounded-xl"><span>❌</span><p class="text-sm text-red-700">${m}</p></div>`),
    ...w.map(m => `<div class="flex items-start gap-3 p-4 bg-amber-50 border border-amber-200 rounded-xl"><span>⚠️</span><p class="text-sm text-amber-700">${m}</p></div>`),
  ].join('');
}

function updateDownloadBtn(s) {
  const btn = $('tax-download-btn');
  const hint = $('tax-download-hint');
  const reportBtn = $('tax-report-btn');
  const hasErr = s.validation_errors && s.validation_errors.length > 0;
  const itr = s.itr_form || null;
  if (!itr) { btn.disabled = true; hint.textContent = 'Compute tax first'; return; }
  if (!hasErr) {
    btn.disabled = false;
    btn.className = 'bg-emerald-600 text-white px-8 py-4 rounded-2xl text-base font-extrabold hover:bg-emerald-700 cursor-pointer transition-all';
    btn.textContent = `📋 Review & Download ${itr}`;
    hint.textContent = 'Review your filing summary, then download and upload to the income tax portal.';
  } else {
    btn.disabled = true;
    btn.className = 'bg-gray-300 text-gray-500 px-8 py-4 rounded-2xl text-base font-extrabold cursor-not-allowed';
    btn.textContent = `📋 Review & Download ${itr}`;
    hint.textContent = 'Fix validation errors first';
  }
  // Enable verification report button if any section is confirmed
  if (reportBtn) {
    const hasConfirmations = s.confirmed_sections && s.confirmed_sections.length > 0;
    if (hasConfirmations) {
      reportBtn.disabled = false;
      reportBtn.className = 'bg-white text-gray-700 border-2 border-gray-300 px-6 py-4 rounded-2xl text-sm font-bold hover:border-emerald-500 hover:text-emerald-700 cursor-pointer transition-all';
    } else {
      reportBtn.disabled = true;
      reportBtn.className = 'bg-gray-200 text-gray-400 px-6 py-4 rounded-2xl text-sm font-bold cursor-not-allowed';
    }
  }
}

async function downloadITR() {
  try {
    if (typeof trackEvent === 'function') trackEvent('tax_itr_download');
    const r = await fetch('/tax/itr-json/2026-27');
    if (!r.ok) {
      const err = await r.json().catch(() => null);
      const detail = err && err.detail;
      let msg = '';
      let hint = '';
      let isSchemaFailure = false;

      if (detail && detail.unconfirmed_sections) {
        msg = 'Some sections are not yet verified';
        hint = `Please verify the following sections before downloading: ${detail.unconfirmed_sections.join(', ')}.`;
      } else if (detail && detail.message) {
        msg = detail.message;
        // Detect schema validation failure (our builder bug, not user's fault)
        if (r.status === 500 && detail.errors && detail.message.includes('schema')) {
          isSchemaFailure = true;
          msg = 'Something went wrong on our side while generating your ITR file.';
          hint = 'Arth is looking into it — hang tight.';
        } else {
          hint = (detail.errors || []).join('. ') || (detail.hint || '');
        }
      } else if (typeof detail === 'string') {
        msg = detail;
      } else {
        msg = 'Failed to generate ITR JSON';
      }

      // Show inline error below the download button
      const hintEl = $('tax-download-hint');
      if (hintEl) {
        hintEl.innerHTML = `<span class="text-red-600 font-bold">❌ ${msg}</span>${hint ? `<br><span class="text-red-500">${hint}</span>` : ''}`;
      }

      // On schema failure: auto-feed errors to Arth so the agent can attempt a fix
      if (isSchemaFailure && detail.errors) {
        const schemaErrors = detail.errors.slice(0, 5).join('\n• ');
        const arthPrompt = (
          `The ITR JSON I generated failed schema validation against the official CBDT schema. ` +
          `These are the errors:\n• ${schemaErrors}\n\n` +
          `Please review my filing data, fix any missing or incorrect fields that caused these, ` +
          `and let me know when I should try downloading again.`
        );
        // Small delay so user sees the message first, then Arth opens
        setTimeout(() => openAndChat(arthPrompt), 1500);
      }

      return;
    }
    const b = await r.blob();
    const u = URL.createObjectURL(b);
    const a = document.createElement('a');
    a.href = u; a.download = 'ITR_2026-27.json';
    document.body.appendChild(a); a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(u);
    // Success hint
    const hintEl = $('tax-download-hint');
    if (hintEl) hintEl.innerHTML = '<span class="text-emerald-600 font-bold">✅ Downloaded! Upload to incometax.gov.in</span>';
  } catch (e) {
    const hintEl = $('tax-download-hint');
    if (hintEl) hintEl.innerHTML = '<span class="text-red-600 font-bold">❌ Download failed. Try again.</span>';
  }
}


async function downloadVerificationReport() {
  if (!window.jspdf || !window.jspdf.jsPDF) {
    const hintEl = $('tax-download-hint');
    if (hintEl) hintEl.innerHTML = '<span class="text-red-600 font-bold">❌ PDF library not loaded. Please refresh the page and try again.</span>';
    return;
  }

  try {
    if (typeof trackEvent === 'function') trackEvent('tax_verification_report_download');
    const r = await fetch('/tax/verification-report/2026-27');
    if (!r.ok) {
      const err = await r.json().catch(() => null);
      const msg = (err && err.detail) || 'Failed to load verification data.';
      const hintEl = $('tax-download-hint');
      if (hintEl) hintEl.innerHTML = `<span class="text-red-600 font-bold">❌ ${typeof msg === 'string' ? msg : msg.message || 'Error'}</span>`;
      return;
    }
    const data = await r.json();
    _generateVerificationPDF(data);
  } catch (e) {
    console.error('Verification report error:', e);
    const hintEl = $('tax-download-hint');
    if (hintEl) hintEl.innerHTML = '<span class="text-red-600 font-bold">❌ Report generation failed.</span>';
  }
}

function _generateVerificationPDF(data) {
  const jsPDF = window.jspdf.jsPDF;
  const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });

  // jsPDF default fonts don't support ₹ — replace throughout
  const _sanitize = (s) => s ? String(s).replace(/₹/g, 'Rs.') : s;
  const _fmtAmount = (n) => {
    if (n == null) return '\u2014';
    const num = typeof n === 'number' ? n : parseFloat(n);
    if (isNaN(num)) return String(n);
    if (num === 0) return 'Rs.0';
    return 'Rs.' + Math.round(num).toLocaleString('en-IN');
  };

  const margin = 15;
  const pageWidth = doc.internal.pageSize.getWidth();
  const contentWidth = pageWidth - margin * 2;
  let y = margin;

  // Colors
  const teal = [13, 115, 119];
  const dark = [31, 41, 55];
  const gray = [107, 114, 128];
  const green = [5, 150, 105];
  const red = [220, 38, 38];
  const amber = [217, 119, 6];

  // --- Header ---
  doc.setFontSize(16);
  doc.setTextColor(...teal);
  doc.setFont('helvetica', 'bold');
  doc.text('Arth \u2014 Tax Filing Verification Report', margin, y);
  y += 8;

  // Filing info line
  doc.setFontSize(9);
  doc.setTextColor(...gray);
  doc.setFont('helvetica', 'normal');
  const filing = data.filing;
  const metaParts = [];
  if (filing.name) metaParts.push(`Name: ${filing.name}`);
  if (filing.pan) metaParts.push(`PAN: ${filing.pan}`);
  metaParts.push(`AY: ${filing.assessment_year}`);
  if (filing.regime) metaParts.push(`Regime: ${filing.regime}`);
  if (filing.itr_form) metaParts.push(`Form: ${filing.itr_form}`);
  metaParts.push(`Generated: ${new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}`);
  doc.text(_sanitize(metaParts.join('  |  ')), margin, y);
  y += 6;

  // Divider
  doc.setDrawColor(229, 231, 235);
  doc.line(margin, y, pageWidth - margin, y);
  y += 6;

  // --- Summary ---
  doc.setFontSize(11);
  doc.setTextColor(...teal);
  doc.setFont('helvetica', 'bold');
  doc.text('Verification Summary', margin, y);
  y += 6;

  doc.setFontSize(9);
  doc.setTextColor(...dark);
  doc.setFont('helvetica', 'normal');
  const summary = data.summary;
  doc.text(`${summary.verified_count} of ${summary.total_sections} sections verified. ${summary.flagged_count} field(s) flagged during review.`, margin, y);
  y += 10;

  // --- Section names mapping ---
  const sectionNames = {
    salary: 'Salary Income', interest: 'Interest Income', capgains: 'Capital Gains',
    house: 'House Property', dividends: 'Dividend Income', crypto: 'Crypto / VDA',
    freelance: 'Freelance / Business', winnings: 'Winnings', deductions: 'Deductions (Ch VI-A)',
    tds: 'Taxes Paid (TDS/TCS)',
  };

  const verdictLabels = {
    matches_source: 'Matches source', user_confirmed: 'User confirmed',
    calculated: 'Calculated', flagged: 'Flagged',
  };

  const sourceLabels = {
    form_16: 'Form 16', ais: 'AIS', bank_cert: 'Bank Cert', cg_statement: 'CG Statement',
    broker_pnl: 'Broker P&L', user_verbal: 'User (verbal)', derived: 'Derived',
  };

  // --- Per-section tables ---
  for (const section of data.sections) {
    // Check if we need a new page
    if (y > 250) { doc.addPage(); y = margin; }

    const displayName = sectionNames[section.section] || section.section;
    const statusColor = section.status === 'verified' ? green : red;
    const statusLabel = section.status === 'verified' ? 'Verified' : 'Not Verified';

    doc.setFontSize(10);
    doc.setTextColor(...dark);
    doc.setFont('helvetica', 'bold');
    doc.text(`${displayName} \u2014 `, margin, y);
    const nameWidth = doc.getTextWidth(`${displayName} \u2014 `);
    doc.setTextColor(...statusColor);
    doc.text(statusLabel, margin + nameWidth, y);
    y += 5;

    if (section.summary) {
      doc.setFontSize(8);
      doc.setTextColor(...gray);
      doc.setFont('helvetica', 'italic');
      const summaryLines = doc.splitTextToSize(`"${_sanitize(section.summary)}"`, contentWidth - 5);
      doc.text(summaryLines, margin + 2, y);
      y += summaryLines.length * 4 + 2;
    }

    if (section.judgements && section.judgements.length > 0) {
      const tableBody = section.judgements.map(j => {
        const fieldName = j.field.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
        const value = j.value != null ? _sanitize(_fmtAmount(j.value)) : '\u2014';
        const verdict = verdictLabels[j.verdict] || j.verdict;
        const source = sourceLabels[j.source] || j.source || '\u2014';
        const note = _sanitize(j.note) || '\u2014';
        return [fieldName, value, verdict, source, note];
      });

      doc.autoTable({
        startY: y,
        margin: { left: margin, right: margin },
        head: [['Field', 'Value', 'Verdict', 'Source', 'Note']],
        body: tableBody,
        styles: { fontSize: 7.5, cellPadding: 2, textColor: gray },
        headStyles: { fillColor: [249, 250, 251], textColor: dark, fontStyle: 'bold', lineWidth: 0.2, lineColor: [229, 231, 235] },
        columnStyles: {
          0: { cellWidth: 30 },
          1: { cellWidth: 22 },
          2: { cellWidth: 22 },
          3: { cellWidth: 22 },
          4: { cellWidth: 'auto' },
        },
        bodyStyles: { lineWidth: 0.1, lineColor: [229, 231, 235] },
        didParseCell: function(hookData) {
          if (hookData.section === 'body' && hookData.column.index === 2) {
            const verdict = hookData.cell.raw;
            if (verdict === 'Flagged') hookData.cell.styles.textColor = red;
            else if (verdict === 'Calculated') hookData.cell.styles.textColor = amber;
            else if (verdict === 'Matches source') hookData.cell.styles.textColor = green;
          }
        },
      });

      y = doc.lastAutoTable.finalY + 6;
    } else if (section.status === 'unverified') {
      doc.setFontSize(8);
      doc.setTextColor(...red);
      doc.setFont('helvetica', 'normal');
      doc.text('This section has data but was not verified by Arth.', margin + 2, y);
      y += 6;
    }

    y += 3;
  }

  // --- Disclaimer ---
  if (y > 260) { doc.addPage(); y = margin; }
  y += 5;
  doc.setDrawColor(229, 231, 235);
  doc.line(margin, y, pageWidth - margin, y);
  y += 5;
  doc.setFontSize(7);
  doc.setTextColor(...gray);
  doc.setFont('helvetica', 'italic');
  const disclaimer = 'This report is generated by Arth (askarth.com) as a verification aid. It is NOT professional tax advice. For complex cases, consult a qualified Chartered Accountant. The user is responsible for verifying all data before filing on incometax.gov.in.';
  const disclaimerLines = doc.splitTextToSize(disclaimer, contentWidth);
  doc.text(disclaimerLines, margin, y);

  // Save
  const filename = `Arth_Verification_Report_AY${(filing.assessment_year || '2026-27').replace('-', '_')}.pdf`;
  doc.save(filename);

  // Success hint
  const hintEl = $('tax-download-hint');
  if (hintEl) hintEl.innerHTML = '<span class="text-emerald-600 font-bold">\u2705 Verification report downloaded!</span>';
}


// --- Drag & Drop Init ---
(function initDropZones() {
  ['form16', 'ais', 'other_docs'].forEach(t => {
    const zone = $(`tax-drop-zone-${t}`);
    const inp = $(`tax-file-input-${t}`);
    if (!zone || !inp) return;
    ['dragenter', 'dragover'].forEach(evt => {
      zone.addEventListener(evt, e => { e.preventDefault(); e.stopPropagation(); zone.classList.add('dragover'); });
    });
    ['dragleave', 'drop'].forEach(evt => {
      zone.addEventListener(evt, e => { e.preventDefault(); e.stopPropagation(); zone.classList.remove('dragover'); });
    });
    zone.addEventListener('drop', e => _stageTaxFile(t, e.dataTransfer.files));
    inp.addEventListener('change', e => _stageTaxFile(t, e.target.files));
  });

  // AIS: re-check upload button when PAN/DOB fields change
  const panField = $('tax-ais-pan');
  const dobField = $('tax-ais-dob');
  if (panField) panField.addEventListener('input', () => _updateUploadBtnState('ais'));
  if (dobField) {
    dobField.addEventListener('input', (e) => {
      const el = e.target;
      // Strip everything except digits from raw input
      let digits = el.value.replace(/[^0-9]/g, '');

      // Smart auto-pad: if first digit of day is 4-9, prefix 0
      if (digits.length === 1 && parseInt(digits[0]) >= 4) {
        digits = '0' + digits;
      }
      // If first digit of month (position 2) is 2-9, prefix 0
      if (digits.length === 3 && parseInt(digits[2]) >= 2) {
        digits = digits.slice(0, 2) + '0' + digits.slice(2);
      }

      // Clamp day to 31, month to 12
      if (digits.length >= 2) {
        let dd = parseInt(digits.slice(0, 2));
        if (dd > 31) digits = '31' + digits.slice(2);
        if (dd === 0) digits = '01' + digits.slice(2);
      }
      if (digits.length >= 4) {
        let mm = parseInt(digits.slice(2, 4));
        if (mm > 12) digits = digits.slice(0, 2) + '12' + digits.slice(4);
        if (mm === 0) digits = digits.slice(0, 2) + '01' + digits.slice(4);
      }

      // Cap at 8 digits
      if (digits.length > 8) digits = digits.slice(0, 8);

      // Format with slashes
      let formatted = '';
      if (digits.length <= 2) formatted = digits;
      else if (digits.length <= 4) formatted = digits.slice(0, 2) + '/' + digits.slice(2);
      else formatted = digits.slice(0, 2) + '/' + digits.slice(2, 4) + '/' + digits.slice(4);

      el.value = formatted;
      _updateUploadBtnState('ais');
    });
  }
})();

// --- Page Init ---
(async function init() {
  try { await checkSession(); } catch (e) { /* redirect handled by checkSession */ }
  loadUploadedDocs();
  prefillAISCredentials();
  prefillPersonalInfo();
  initPersonalInfoAutoSave();
})();

// Load existing uploaded documents from API
async function loadUploadedDocs() {
  try {
    const res = await fetch('/tax/documents/2026-27');
    if (!res.ok) return;
    const data = await res.json();
    const docs = data.documents || [];
    docs.forEach(doc => {
      const docType = doc.doc_type === 'form16' ? 'form16' : doc.doc_type === 'ais' ? 'ais' : doc.doc_type === 'other' ? 'other_docs' : null;
      if (!docType) return;
      addUploadedFile(docType, doc.filename || 'Document', doc.id);
      // Hide upload area and show "Add more"
      const area = $(`tax-upload-area-${docType}`);
      if (area) area.classList.add('hidden');
      const addMore = $(`tax-add-more-${docType}`);
      if (addMore) addMore.classList.remove('hidden');
      // Update badge
      const badge = $(`badge-${docType}`);
      if (badge) {
        badge.textContent = 'Uploaded';
        badge.className = 'px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full badge-done';
      }
    });
  } catch (e) { console.error('Failed to load docs:', e); }
}


// --- Handle tax_section_confirmed action from Arth's tool call ---
function renderActionComponent(type, data, container) {
  if (type === 'tax_section_confirmed' && data && data.section) {
    const section = data.section;
    // Update badge to Confirmed
    _setBadge(section, 'Confirmed', 'badge-done');
    // Hide the verify button and reset its state
    const btn = $(`confirm-income-${section}`);
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '✓ Confirmed';
      btn.classList.remove('border-blue-300', 'text-blue-500', 'bg-blue-50');
      btn.classList.add('border-emerald-500', 'text-emerald-600', 'bg-emerald-50');
      setTimeout(() => btn.classList.add('hidden'), 2000);
    }
    // Clear fallback timer and hide manual confirm button
    if (_verifyTimers[section]) { clearTimeout(_verifyTimers[section]); delete _verifyTimers[section]; }
    const manualBtn = $(`manual-confirm-${section}`);
    if (manualBtn) manualBtn.classList.add('hidden');

    // Render a compact confirmation card in chat
    const el = document.createElement('div');
    el.className = 'bg-emerald-50 border border-emerald-200 rounded-xl p-3 text-sm';
    const progress = data.progress ? ` (${data.progress.confirmed}/${data.progress.total} sections done)` : '';
    el.innerHTML = `<span class="font-bold text-emerald-700">✅ ${esc(section)} confirmed</span><span class="text-emerald-600 text-xs ml-2">${esc(data.summary || '')}${esc(progress)}</span>`;
    container.appendChild(el);
    return;
  }
  // Unrecognized component: render nothing.
}
window.renderActionComponent = renderActionComponent;


// ---------------------------------------------------------------------------
// Contextual help — adds helper text below "Verify with Arth" buttons
// ---------------------------------------------------------------------------

(function() {
  const _VERIFY_HELP_TEXT = 'Arth will cross-check these numbers against your documents and confirm.';

  function _addVerifyHelpers() {
    document.querySelectorAll('.confirm-card-btn').forEach(btn => {
      // Skip if helper already added
      if (btn.nextElementSibling && btn.nextElementSibling.classList.contains('verify-helper')) return;
      const helper = document.createElement('p');
      helper.className = 'verify-helper text-[11px] text-gray-400 text-center mt-1.5';
      helper.textContent = _VERIFY_HELP_TEXT;
      btn.insertAdjacentElement('afterend', helper);
    });
  }

  // Run after DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _addVerifyHelpers);
  } else {
    _addVerifyHelpers();
  }
})();

// ---------------------------------------------------------------------------
// Tab state persistence — restore last visited tab on page load
// ---------------------------------------------------------------------------

(function() {
  function _restoreTab() {
    const saved = sessionStorage.getItem('arth_tax_tab');
    if (saved && saved !== 'documents') {
      // Only restore if docs are uploaded (gate would block otherwise)
      if (_hasRequiredDocs()) {
        switchTaxTab(saved);
      }
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(_restoreTab, 200));
  } else {
    setTimeout(_restoreTab, 200);
  }
})();

// ---------------------------------------------------------------------------
// Refresh summary button
// ---------------------------------------------------------------------------
async function refreshTaxSummary() {
  const btn = $('refresh-summary-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Refreshing...'; }
  await loadSummary();
  if (btn) { btn.disabled = false; btn.innerHTML = '<svg class="w-3.5 h-3.5 inline mr-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>Refresh'; }
}

// ---------------------------------------------------------------------------
// Refresh income sources button
// ---------------------------------------------------------------------------
async function refreshIncomeData() {
  const btn = $('refresh-income-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Refreshing...'; }

  // Clear all input fields within the income tab
  const incomePanel = $('tab-income');
  if (incomePanel) {
    incomePanel.querySelectorAll('input[id^="tax-f-"], input[id^="tax-m-"]').forEach(el => { el.value = ''; });
  }

  // Reset summary tile values
  ['salary-summary-amount', 'interest-summary-amount', 'capgains-summary-amount',
   'house-summary-amount', 'dividends-summary-amount', 'crypto-summary-amount',
   'freelance-summary-amount', 'winnings-summary-amount'].forEach(id => {
    const el = $(id); if (el) el.textContent = '';
  });
  ['salary-s-gross', 'salary-s-perq', 'salary-s-exempt',
   'interest-s-savings', 'interest-s-fd', 'interest-s-other', 'interest-s-80tta',
   'capgains-s-stcg', 'capgains-s-ltcg', 'capgains-s-fno', 'capgains-s-net',
   'house-s-rental', 'house-s-interest', 'house-s-net',
   'dividends-s-total', 'dividends-s-count'].forEach(id => {
    const el = $(id); if (el) el.textContent = '—';
  });

  // Reset the prefill guard so data is reloaded from server
  _incomePrefilledOnce = false;
  await prefillIncomeFields();

  if (btn) { btn.disabled = false; btn.innerHTML = '<svg class="w-3.5 h-3.5 inline mr-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>Refresh'; }
}

// ---------------------------------------------------------------------------
// Refresh deductions / tax saving button
// ---------------------------------------------------------------------------
async function refreshDeductionsData() {
  const btn = $('refresh-deductions-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Refreshing...'; }

  // Clear all input fields within the deductions tab
  const dedPanel = $('tab-deductions');
  if (dedPanel) {
    dedPanel.querySelectorAll('input[id^="tax-f-"], input[id^="tax-m-"]').forEach(el => { el.value = ''; });
  }

  // Reset summary tile values
  ['ded-s-80c', 'ded-s-nps', 'ded-s-80d', 'ded-s-total',
   'tds-s-salary', 'tds-s-other', 'tds-s-total'].forEach(id => {
    const el = $(id); if (el) el.textContent = '—';
  });

  // Reset the prefill guard so data is reloaded from server
  _deductionsPrefilledOnce = false;
  await prefillDeductions();

  if (btn) { btn.disabled = false; btn.innerHTML = '<svg class="w-3.5 h-3.5 inline mr-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>Refresh'; }
}

// ---------------------------------------------------------------------------
// Preferred regime toggle
// ---------------------------------------------------------------------------
async function setPreferredRegime(regime) {
  try {
    const res = await fetch('/tax/regime/2026-27', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ regime }),
    });
    if (!res.ok) { alert('Could not set regime preference.'); return; }
    // Update toggle UI
    ['auto', 'old', 'new'].forEach(r => {
      const btn = $(`regime-btn-${r}`);
      if (!btn) return;
      const active = (regime === null ? r === 'auto' : r === regime);
      btn.className = `regime-toggle-btn px-3 py-1.5 rounded-lg transition-colors ${
        active ? 'bg-white shadow text-gray-800' : 'text-gray-500 hover:text-gray-700'
      }`;
    });
    // Recompute + reload summary to reflect the override
    const compRes = await fetch('/tax/compute/2026-27', { method: 'POST' });
    if (compRes.ok) await loadSummary();
  } catch (e) { console.error('setPreferredRegime error:', e); }
}

// ---------------------------------------------------------------------------
// Clear filing (soft delete)
// ---------------------------------------------------------------------------
async function clearFiling() {
  if (!confirm('Clear all filing data? You can start again — nothing is permanently deleted.')) return;
  try {
    const res = await fetch('/tax/filing/2026-27', { method: 'DELETE' });
    if (res.ok) {
      location.reload();
    } else {
      const e = await res.json().catch(() => null);
      alert(e?.detail || 'Could not clear filing.');
    }
  } catch (e) { alert('Network error. Try again.'); }
}

// ---------------------------------------------------------------------------
// Manual confirm section (fallback when agent times out)
// ---------------------------------------------------------------------------

// Track pending verify timers: { section -> timeoutId }
const _verifyTimers = {};

async function manualConfirmSection(section) {
  const btn = $(`manual-confirm-${section}`);
  if (btn) { btn.disabled = true; btn.textContent = 'Confirming...'; }
  try {
    const res = await fetch(`/tax/confirm-section/2026-27`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ section }),
    });
    if (res.ok) {
      // Mirror what renderActionComponent does on AI confirm
      _setBadge(section, 'Confirmed', 'badge-done');
      const verifyBtn = $(`confirm-income-${section}`);
      if (verifyBtn) {
        verifyBtn.disabled = false;
        verifyBtn.innerHTML = '✓ Confirmed';
        verifyBtn.classList.remove('border-blue-300', 'text-blue-500', 'bg-blue-50');
        verifyBtn.classList.add('border-emerald-500', 'text-emerald-600', 'bg-emerald-50');
        setTimeout(() => verifyBtn.classList.add('hidden'), 1500);
      }
      if (btn) btn.classList.add('hidden');
      if (_verifyTimers[section]) { clearTimeout(_verifyTimers[section]); delete _verifyTimers[section]; }
    } else {
      const e = await res.json().catch(() => null);
      alert(e?.detail || 'Could not confirm section.');
      if (btn) { btn.disabled = false; btn.textContent = 'Confirm manually (skip AI)'; }
    }
  } catch (e) {
    alert('Network error. Try again.');
    if (btn) { btn.disabled = false; btn.textContent = 'Confirm manually (skip AI)'; }
  }
}


// ---------------------------------------------------------------------------
// ITR Final Preview Modal (#12)
// ---------------------------------------------------------------------------

async function openItrPreview() {
  $('itr-preview-modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
  const content = $('itr-preview-content');
  content.innerHTML = '<p class="text-sm text-gray-400 text-center py-8">Loading filing summary...</p>';

  try {
    const res = await fetch('/tax/summary/2026-27');
    if (!res.ok) { content.innerHTML = '<p class="text-sm text-red-500 text-center py-8">Could not load summary.</p>'; return; }
    const d = await res.json();
    const s = d.summary;
    if (!s) { content.innerHTML = '<p class="text-sm text-red-500 text-center py-8">No summary available. Compute tax first.</p>'; return; }
    content.innerHTML = _renderPreviewContent(s);
  } catch (e) {
    content.innerHTML = '<p class="text-sm text-red-500 text-center py-8">Network error.</p>';
  }
}

function closeItrPreview() {
  $('itr-preview-modal').classList.add('hidden');
  document.body.style.overflow = '';
}

async function downloadITRFromPreview() {
  closeItrPreview();
  await downloadITR();
}

function _previewRow(label, value, highlight) {
  if (!value || value === '₹0' || value === '—') return '';
  const cls = highlight ? 'font-extrabold text-emerald-700' : 'font-bold text-gray-900';
  return `<div class="flex justify-between py-2 border-b border-gray-100 last:border-0">
    <span class="text-sm text-gray-500">${esc(label)}</span>
    <span class="text-sm ${cls}">${esc(String(value))}</span>
  </div>`;
}

function _renderPreviewContent(s) {
  const c = s.computation || {};
  const rec = c.recommended_regime || '';
  const recComp = rec === 'new' ? (c.new_regime || {}) : (c.old_regime || {});
  const income = s.income || {};
  const sal = income.salary || {};
  const ded = s.deductions || {};
  const tds = s.taxes_paid || {};
  const personal = s.personal_info || {};

  const sections = [];

  // Personal info
  sections.push(`<div>
    <h3 class="text-xs font-bold text-gray-400 uppercase tracking-wide mb-2">Personal Info</h3>
    <div class="bg-gray-50 rounded-xl px-4 py-1">
      ${_previewRow('Name', personal.name || '—')}
      ${personal.pan ? _previewRow('PAN', '●●●●●' + String(personal.pan).slice(-5)) : ''}
      ${_previewRow('Assessment Year', '2026-27')}
      ${_previewRow('ITR Form', s.itr_form || '—')}
      ${_previewRow('Regime', rec ? (rec === 'new' ? 'New Regime (115BAC)' : 'Old Regime') : '—')}
    </div>
  </div>`);

  // Income
  const salaryGross = sal.gross_salary || sal.salary_17_1 || 0;
  const netSalary = sal.net_salary || sal.income_from_salary || 0;
  const interestTotal = (income.interest || {}).total_interest || 0;
  const capGainsNet = (income.capital_gains || {}).net_gain || 0;
  const houseProp = (income.house_property || {}).net_annual_value || 0;
  const otherIncome = (income.other_income || {}).total || 0;

  const incomeRows = [
    salaryGross ? _previewRow('Gross Salary', _inr(salaryGross)) : '',
    netSalary ? _previewRow('Net Salary (after exemptions)', _inr(netSalary)) : '',
    interestTotal ? _previewRow('Interest Income', _inr(interestTotal)) : '',
    capGainsNet ? _previewRow('Capital Gains (net)', _inr(capGainsNet)) : '',
    houseProp ? _previewRow('House Property', _inr(houseProp)) : '',
    otherIncome ? _previewRow('Other Income', _inr(otherIncome)) : '',
    _previewRow('Taxable Income', _inr(recComp.taxable_income || 0)),
  ].join('');
  sections.push(`<div>
    <h3 class="text-xs font-bold text-gray-400 uppercase tracking-wide mb-2">Income</h3>
    <div class="bg-gray-50 rounded-xl px-4 py-1">${incomeRows}</div>
  </div>`);

  // Deductions
  const totalDed = ded.total_deductions || recComp.total_deductions || 0;
  if (totalDed > 0) {
    const d80c = ded.section_80c || 0;
    const d80d = ded.health_insurance || 0;
    const dNps = (ded.nps_80ccd || 0) + (ded.nps_employer_80ccd2 || 0);
    const dedRows = [
      d80c ? _previewRow('80C', _inr(d80c)) : '',
      d80d ? _previewRow('80D Health', _inr(d80d)) : '',
      dNps ? _previewRow('NPS (80CCD)', _inr(dNps)) : '',
      _previewRow('Total Deductions', _inr(totalDed)),
    ].join('');
    sections.push(`<div>
      <h3 class="text-xs font-bold text-gray-400 uppercase tracking-wide mb-2">Deductions</h3>
      <div class="bg-gray-50 rounded-xl px-4 py-1">${dedRows}</div>
    </div>`);
  }

  // Tax
  const tdsTotal = (tds.total_tds || 0) + (tds.advance_tax || 0) + (tds.self_assessment_tax || 0);
  const payable = recComp.tax_refund_or_payable || 0;
  const taxRows = [
    _previewRow('Total Tax Liability', _inr(recComp.total_tax_liability || 0)),
    tdsTotal ? _previewRow('TDS / Advance Tax Paid', _inr(tdsTotal)) : '',
    `<div class="flex justify-between py-2">
      <span class="text-sm font-bold ${payable >= 0 ? 'text-gray-800' : 'text-gray-800'}">${payable >= 0 ? 'Balance Payable' : 'Refund Due'}</span>
      <span class="text-base font-extrabold ${payable >= 0 ? 'text-red-600' : 'text-emerald-600'}">${_inr(Math.abs(payable))}</span>
    </div>`,
  ].join('');
  sections.push(`<div>
    <h3 class="text-xs font-bold text-gray-400 uppercase tracking-wide mb-2">Tax</h3>
    <div class="bg-gray-50 rounded-xl px-4 py-1">${taxRows}</div>
  </div>`);

  // Confirmed sections
  const confirmed = s.confirmed_sections || [];
  if (confirmed.length > 0) {
    sections.push(`<div>
      <h3 class="text-xs font-bold text-gray-400 uppercase tracking-wide mb-2">Confirmed Sections</h3>
      <div class="flex flex-wrap gap-2">
        ${confirmed.map(sec => `<span class="px-3 py-1 bg-emerald-50 text-emerald-700 text-xs font-bold rounded-full border border-emerald-200">✓ ${esc(sec)}</span>`).join('')}
      </div>
    </div>`);
  }

  // Warnings
  const warnings = s.validation_warnings || [];
  if (warnings.length > 0) {
    sections.push(`<div>
      <h3 class="text-xs font-bold text-amber-500 uppercase tracking-wide mb-2">Warnings</h3>
      <div class="space-y-2">
        ${warnings.map(w => `<div class="text-xs text-amber-700 bg-amber-50 rounded-lg px-3 py-2 border border-amber-200">${esc(typeof w === 'string' ? w : (w.message || JSON.stringify(w)))}</div>`).join('')}
      </div>
    </div>`);
  }

  return sections.join('');
}

// ===========================================================================
// Foreign Assets — Dynamic Accounts (Schedule FA)
// ===========================================================================

let _faAccountCounter = 0;

function addForeignAccount(data = null) {
  const list = $('fa-accounts-list');
  if (!list) return;
  const idx = _faAccountCounter++;
  const acct = data || {};

  const row = document.createElement('div');
  row.className = 'bg-sky-50 rounded-lg p-3 relative';
  row.id = `fa-acct-${idx}`;
  row.innerHTML = `
    <div class="flex items-center justify-between mb-2">
      <p class="text-[10px] font-semibold text-sky-700 uppercase tracking-wide">Account ${idx + 1}</p>
      <button type="button" onclick="removeForeignAccount(${idx})" class="text-xs text-red-400 hover:text-red-600 font-bold">✕ Remove</button>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <div><label class="tax-label">Broker / Bank Name</label><input data-fa="institution_name" type="text" placeholder="e.g. Vested / Interactive Brokers" class="tax-input text-xs" value="${_esc(acct.institution_name || acct.bank_name || '')}"></div>
      <div><label class="tax-label">Country</label><input data-fa="country_name" type="text" placeholder="United States" class="tax-input text-xs" value="${_esc(acct.country_name || 'United States')}"></div>
      <div><label class="tax-label">Account Number</label><input data-fa="account_number" type="text" placeholder="Brokerage account #" class="tax-input text-xs" value="${_esc(acct.account_number || '')}"></div>
      <div><label class="tax-label">Account Opened</label><input data-fa="account_open_date" type="date" class="tax-input text-xs" value="${_esc(acct.account_open_date || '')}"></div>
      <div><label class="tax-label">Peak Balance (₹)</label><input data-fa="peak_balance" type="text" placeholder="₹" class="tax-input text-xs" value="${acct.peak_balance ? _fmtInr(acct.peak_balance) : ''}"></div>
      <div><label class="tax-label">Closing Balance Dec 31 (₹)</label><input data-fa="closing_balance" type="text" placeholder="₹" class="tax-input text-xs" value="${acct.closing_balance ? _fmtInr(acct.closing_balance) : ''}"></div>
    </div>
  `;
  list.appendChild(row);
}

function removeForeignAccount(idx) {
  const row = $(`fa-acct-${idx}`);
  if (row) row.remove();
}

function _prefillForeignAccounts(faData) {
  const list = $('fa-accounts-list');
  if (!list) return;
  // Clear existing rows
  list.innerHTML = '';
  _faAccountCounter = 0;

  // Add custodial accounts
  const custodial = faData.custodial_accounts || [];
  for (const acct of custodial) {
    addForeignAccount(acct);
  }

  // Add bank accounts
  const banks = faData.bank_accounts || [];
  for (const acct of banks) {
    addForeignAccount({
      institution_name: acct.bank_name || '',
      country_name: acct.country_name || '',
      account_number: acct.account_number || '',
      account_open_date: acct.account_open_date || '',
      peak_balance: acct.peak_balance || 0,
      closing_balance: acct.closing_balance || 0,
    });
  }

  // If no accounts exist, add one empty row
  if (custodial.length === 0 && banks.length === 0) {
    addForeignAccount();
  }
}

function _esc(s) {
  if (!s) return '';
  return String(s).replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

async function saveForeignAssets() {
  // Collect all account rows
  const list = $('fa-accounts-list');
  if (!list) return;

  const accounts = [];
  const rows = list.querySelectorAll('[id^="fa-acct-"]');
  for (const row of rows) {
    const inputs = row.querySelectorAll('[data-fa]');
    const acct = {};
    for (const inp of inputs) {
      const field = inp.getAttribute('data-fa');
      if (field === 'peak_balance' || field === 'closing_balance') {
        acct[field] = parseFloat(inp.value.replace(/[^0-9]/g, '')) || 0;
      } else {
        acct[field] = inp.value.trim();
      }
    }
    // Skip empty rows (no name and no balances)
    if (!acct.institution_name && !acct.peak_balance && !acct.closing_balance) continue;
    accounts.push(acct);
  }

  // Build the foreign_assets payload
  const payload = {
    foreign_assets: {
      custodial_accounts: accounts.map(a => ({
        institution_name: a.institution_name || '',
        country_name: a.country_name || 'United States',
        country_code: 'US',
        account_number: a.account_number || '',
        account_open_date: a.account_open_date || '',
        peak_balance: a.peak_balance || 0,
        closing_balance: a.closing_balance || 0,
        status: 'OWNER',
      })),
    },
  };

  // Include dividend/CG/DTAA fields if filled
  const divIncome = parseFloat(($('fa-dividend-income')?.value || '').replace(/[^0-9]/g, '')) || 0;
  const cgIncome = parseFloat(($('fa-capital-gains')?.value || '').replace(/[^0-9]/g, '')) || 0;

  try {
    await fetch('/tax/manual-input/2026-27', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  } catch (e) { /* non-critical */ }

  // Update summary badge
  const badge = $('badge-foreign_assets');
  if (badge && accounts.length > 0) {
    badge.textContent = `${accounts.length} account${accounts.length > 1 ? 's' : ''}`;
    badge.className = 'px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full badge-autofilled';
  }
}
