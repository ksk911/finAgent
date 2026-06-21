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
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-pill').forEach(b => { b.classList.remove('active'); b.classList.add('inactive'); });
  const panel = $('tab-' + tab);
  if (panel) panel.classList.add('active');
  const btn = document.querySelector(`[data-tabtax="${tab}"]`);
  if (btn) { btn.classList.add('active'); btn.classList.remove('inactive'); }
  document.querySelector('main').scrollTo({ top: 0, behavior: 'smooth' });
  if (tab === 'personal') prefillPersonalInfo();
  if (typeof trackEvent === 'function') trackEvent('tax_tab_switch', { tab });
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

  btn.disabled = true;
  btn.textContent = 'Uploading...';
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

    const res = await fetch('/tax/upload', { method: 'POST', body: fd });
    bar.style.width = '90%';

    if (res.ok) {
      const data = await res.json();
      const result = data.results && data.results[0];
      if (result && result.error) {
        // Parsing failed — show error
        bar.style.width = '0%';
        txt.textContent = '';
        prog.classList.add('hidden');
        alert('Upload failed: ' + result.error);
        btn.textContent = t === 'form16' ? 'Upload Form 16' : 'Upload AIS';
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
      // Show uploaded file in list, hide upload area, show "Add more"
      addUploadedFile(t, file.name);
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
      // After any upload, refresh personal info fields from source data
      prefillPersonalInfo();
      if (typeof trackEvent === 'function') trackEvent('tax_doc_uploaded', { doc_type: t });
    } else {
      txt.textContent = 'Failed';
      setTimeout(() => prog.classList.add('hidden'), 3000);
    }
  } catch (e) {
    console.error(e);
    txt.textContent = 'Failed';
    setTimeout(() => prog.classList.add('hidden'), 3000);
  }
  btn.textContent = t === 'form16' ? 'Upload Form 16' : 'Upload AIS';
  btn.disabled = !_taxPendingFiles[t];
}

// Show uploaded file entry in the list
function addUploadedFile(docType, filename) {
  const list = $(`tax-uploaded-${docType}`);
  if (!list) return;
  list.classList.remove('hidden');
  const item = document.createElement('div');
  item.className = 'flex items-center gap-3 p-3 bg-emerald-50 border border-emerald-100 rounded-xl';
  item.innerHTML = `
    <span class="text-lg">✅</span>
    <div class="flex-1 min-w-0">
      <p class="text-sm font-bold text-gray-800 truncate">${esc(filename)}</p>
      <p class="text-xs text-emerald-600">Successfully uploaded & parsed</p>
    </div>
  `;
  list.appendChild(item);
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
      if (pi && (pi.pan || pi.name)) {
        // Filing has saved personal info — use it
        if (pi.name) _setIfEmpty('pi-name', pi.name);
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

    // From AIS first — most reliable, directly from IT department
    const ais = data.ais;
    if (ais) {
      const aisEntry = Array.isArray(ais) ? ais[0] : ais;
      if (aisEntry) {
        const aisData = aisEntry.ais_data || aisEntry;
        if (aisData.name) _setIfEmpty('pi-name', aisData.name);
        if (aisData.pan) _setIfEmpty('pi-pan', aisData.pan.toUpperCase());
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

        if (name) _setIfEmpty('pi-name', name);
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
    employer_name: 'tax-f-employer-name', employer_tan: 'tax-f-employer-tan',
    gross_salary: 'tax-f-gross-salary', hra_exemption: 'tax-f-hra-exemption',
    lta_exemption: 'tax-f-lta-exemption', standard_deduction: 'tax-f-standard-deduction',
    professional_tax: 'tax-f-professional-tax', tds_deducted: 'tax-f-tds-deducted',
    tds_deposited: 'tax-f-tds-deposited',
    epf_contribution: 'tax-f-epf', ppf_contribution: 'tax-f-ppf',
    elss_investment: 'tax-f-elss', life_insurance: 'tax-f-lic',
    home_loan_principal: 'tax-f-hlp', nps_additional: 'tax-f-nps',
    self_premium: 'tax-f-80d-self', parents_premium: 'tax-f-80d-parents',
    education_loan_interest: 'tax-f-80e', donations_100_pct: 'tax-f-80g-100',
    donations_50_pct: 'tax-f-80g-50', home_loan_interest: 'tax-f-hli',
    savings_interest: 'tax-m-savings-interest', fd_interest: 'tax-m-fd-interest',
    rd_interest: 'tax-m-rd-interest', dividend_income: 'tax-m-dividend',
    rental_income: 'tax-m-rental-income', other_sources: 'tax-m-other-sources',
    equity_stcg: 'tax-m-equity-stcg', equity_ltcg: 'tax-m-equity-ltcg',
    debt_stcg: 'tax-m-debt-stcg', debt_ltcg: 'tax-m-debt-ltcg',
  };
  for (const [f, id] of Object.entries(fields)) {
    const el = $(id);
    if (!el || !el.value) continue;
    if (f === 'employer_name' || f === 'employer_tan') {
      if (el.value.trim()) body[f] = el.value.trim();
    } else {
      const n = parseFloat(el.value.replace(/[^0-9]/g, ''));
      if (n > 0) body[f] = n;
    }
  }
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
    name: 'pi-name', pan: 'pi-pan', aadhaar: 'pi-aadhaar',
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
      'pi-name', 'pi-pan', 'pi-aadhaar', 'pi-dob', 'pi-mobile', 'pi-email',
      'pi-address', 'pi-city', 'pi-state', 'pi-pin',
      'pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc',
    ];
    const allValid = allIds.every(id => _validateField(id));
    if (allValid) savePersonalInfo();
  }, 600);
}

function initPersonalInfoAutoSave() {
  const ids = [
    'pi-name', 'pi-pan', 'pi-aadhaar', 'pi-dob', 'pi-mobile', 'pi-email',
    'pi-address', 'pi-city', 'pi-state', 'pi-pin',
    'pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc', 'pi-bank-type',
  ];
  ids.forEach(id => {
    const el = $(id);
    if (el) {
      el.addEventListener('blur', () => {
        _validateField(id);
        _schedulePersonalInfoSave();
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
    case 'pi-name':
      const nameValid = val.length >= 2;
      _showError(id, val.length > 0 && !nameValid);
      return nameValid || val.length === 0;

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
    identity: ['pi-name', 'pi-pan', 'pi-aadhaar', 'pi-dob'],
    address: ['pi-address', 'pi-city', 'pi-pin', 'pi-state', 'pi-mobile', 'pi-email'],
    bank: ['pi-bank-name', 'pi-bank-acct', 'pi-bank-ifsc'],
  };
  const fields = cardFields[cardId] || [];
  let allValid = true;
  for (const id of fields) {
    if (!_validateField(id)) allValid = false;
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
  const btn = $('compute-btn');
  btn.disabled = true;
  btn.textContent = 'Computing...';
  await saveAllInputs();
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
  btn.disabled = false;
  btn.textContent = 'Calculate Tax & View Summary →';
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
  const hasErr = s.validation_errors && s.validation_errors.length > 0;
  const itr = s.itr_form || null;
  if (!itr) { btn.disabled = true; hint.textContent = 'Compute tax first'; return; }
  if (!hasErr) {
    btn.disabled = false;
    btn.className = 'bg-emerald-600 text-white px-8 py-4 rounded-2xl text-base font-extrabold hover:bg-emerald-700 cursor-pointer transition-all';
    btn.textContent = `📥 Download ${itr} JSON`;
    hint.textContent = 'Upload to income tax portal → verify with Aadhaar OTP → done!';
  } else {
    btn.disabled = true;
    btn.className = 'bg-gray-300 text-gray-500 px-8 py-4 rounded-2xl text-base font-extrabold cursor-not-allowed';
    btn.textContent = `📥 Download ${itr} JSON`;
    hint.textContent = 'Fix validation errors first';
  }
}

async function downloadITR() {
  try {
    if (typeof trackEvent === 'function') trackEvent('tax_itr_download');
    const r = await fetch('/tax/itr-json/2026-27');
    if (!r.ok) { alert('Failed to generate ITR JSON.'); return; }
    const b = await r.blob();
    const u = URL.createObjectURL(b);
    const a = document.createElement('a');
    a.href = u; a.download = 'ITR_2026-27.json';
    document.body.appendChild(a); a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(u);
  } catch (e) { alert('Download failed.'); }
}

// --- Other Documents Upload ---
async function uploadOtherDocs() {
  const file = _taxPendingFiles['other_docs'];
  if (!file) return;

  const btn = $('tax-upload-btn-other_docs');
  const prog = $('tax-upload-progress-other_docs');
  const bar = $('tax-upload-bar-other_docs');
  const txt = $('tax-upload-text-other_docs');

  btn.disabled = true;
  btn.textContent = 'Parsing...';
  prog.classList.remove('hidden');
  bar.style.width = '30%';
  txt.textContent = 'Uploading...';

  const fd = new FormData();
  fd.append('files', file);
  const pwd = ($('tax-pdf-password-other_docs')?.value || '').trim();
  if (pwd) fd.append('password', pwd);

  try {
    bar.style.width = '60%';
    txt.textContent = 'Parsing...';
    const res = await fetch('/tax/upload-other', { method: 'POST', body: fd });
    const result = await res.json();

    bar.style.width = '100%';
    txt.textContent = 'Done';

    if (!res.ok || !result.results || result.results.length === 0) {
      alert('Upload failed: ' + (result.detail || 'Unknown error'));
      btn.textContent = 'Upload & Parse';
      btn.disabled = false;
      prog.classList.add('hidden');
      return;
    }

    const r = result.results[0];
    if (r.error) {
      alert('Parse error: ' + r.error);
      btn.textContent = 'Upload & Parse';
      btn.disabled = false;
      prog.classList.add('hidden');
      return;
    }

    // Add to uploaded files list
    const summaryParts = [];
    if (r.pages) summaryParts.push(r.pages + ' pages');
    if (r.sheets) summaryParts.push(r.sheets.join(', '));
    const summary = summaryParts.length ? (' (' + summaryParts.join(', ') + ')') : '';
    addUploadedFile('other_docs', file.name + summary);

    // Update badge
    const badge = $('badge-other_docs');
    if (badge) {
      badge.textContent = 'Uploaded';
      badge.className = 'px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide rounded-full badge-ok';
    }

    // Hide upload zone, show "Add more"
    const area = $('tax-upload-area-other_docs');
    if (area) area.classList.add('hidden');
    const addMore = $('tax-add-more-other_docs');
    if (addMore) addMore.classList.remove('hidden');

    // Clear pending file
    _taxPendingFiles['other_docs'] = null;
    const inp = $('tax-file-input-other_docs');
    if (inp) inp.value = '';
    const info = $('tax-other_docs-file-info');
    if (info) info.classList.add('hidden');

  } catch (e) {
    alert('Upload failed: ' + e.message);
    btn.textContent = 'Upload & Parse';
    btn.disabled = false;
  } finally {
    setTimeout(() => prog.classList.add('hidden'), 2000);
  }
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
      addUploadedFile(docType, doc.filename || 'Document');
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
