/**
 * Arth — Tax Test Lab Logic (DEV_MODE only)
 * Depends on: common.js, chat.js
 *
 * This file is a self-contained dev tool for seeding tax data,
 * viewing parsed source data, and chatting with the agent about taxes.
 * Safe to remove entirely when the feature is no longer needed.
 */

// --- Helpers ---
function _fmtInr(v) {
  const n = parseInt(String(v || 0).replace(/[^0-9]/g, ''));
  if (!n) return '';
  const s = String(n);
  if (s.length <= 3) return s;
  return s.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ',') + ',' + s.slice(-3);
}

function _fmtInrLive(el) {
  const raw = el.value.replace(/[^0-9]/g, '');
  el.value = _fmtInr(raw);
}

function showToast(msg) {
  let toast = $('tax-test-toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'tax-test-toast';
    toast.className = 'fixed top-20 left-1/2 -translate-x-1/2 bg-emerald-50 border border-emerald-300 text-emerald-800 px-5 py-3 rounded-xl shadow-lg text-sm font-semibold z-50 transition-opacity duration-300';
    document.body.appendChild(toast);
  }
  toast.textContent = msg;
  toast.style.opacity = '1';
  toast.classList.remove('hidden');
  setTimeout(() => { toast.style.opacity = '0'; setTimeout(() => toast.classList.add('hidden'), 300); }, 3000);
}

// --- Source Data Debug ---
function toggleSourceSection(type) {
  const body = $(`source-body-${type}`);
  const chevron = $(`source-chevron-${type}`);
  if (!body) return;
  body.classList.toggle('hidden');
  if (chevron) {
    chevron.style.transform = body.classList.contains('hidden') ? '' : 'rotate(180deg)';
  }
}

async function loadSourceData() {
  try {
    const res = await fetch('/tax/source-data/2026-27');
    if (!res.ok) { showToast('No source data found — seed data first'); return; }
    const data = await res.json();

    const form16Section = $('tax-source-form16-section');
    if (data.form16 && form16Section) {
      form16Section.classList.remove('hidden');
      $('source-json-form16').textContent = JSON.stringify(data.form16, null, 2);
    }

    const aisSection = $('tax-source-ais-section');
    if (data.ais && aisSection) {
      aisSection.classList.remove('hidden');
      $('source-json-ais').textContent = JSON.stringify(data.ais, null, 2);
    }

    showToast('Source data loaded');
  } catch (e) {
    console.error('Failed to load source data:', e);
    showToast('Failed to load source data');
  }
}

// --- Tax Test Presets ---
const TAX_TEST_PRESETS = {
  basic_salaried: {
    form16: {
      employer_name: "Wipro Technologies Ltd",
      employer_tan: "PNEW04567B",
      gross_salary: 1200000, perquisites: 0, profits_in_lieu: 0,
      hra_exemption: 0, lta_exemption: 0, other_exemptions: 0,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 95000, tds_deposited: 95000,
      epf_contribution: 21600, ppf_contribution: 0, elss_investment: 0,
      life_insurance: 0, nps_additional: 0, home_loan_principal: 0,
      "80d_self": 0, "80d_parents": 0, home_loan_interest: 0,
    },
    ais: { interest_entries: [], dividend_entries: [], capital_gains_entries: [] }
  },
  heavy_80c: {
    form16: {
      employer_name: "Infosys Ltd",
      employer_tan: "BLRI08765G",
      gross_salary: 1800000, perquisites: 50000, profits_in_lieu: 0,
      hra_exemption: 144000, lta_exemption: 30000, other_exemptions: 0,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 210000, tds_deposited: 210000,
      epf_contribution: 108000, ppf_contribution: 150000, elss_investment: 50000,
      life_insurance: 25000, nps_additional: 50000, home_loan_principal: 0,
      "80d_self": 25000, "80d_parents": 30000, home_loan_interest: 0,
    },
    ais: {
      interest_entries: [
        { payer_name: "SBI", interest_amount: 8500, tds_deducted: 0, type: "savings" },
      ],
      dividend_entries: [
        { payer_name: "Reliance Industries", amount: 3200, tds_deducted: 0 },
      ],
      capital_gains_entries: []
    }
  },
  capital_gains: {
    form16: {
      employer_name: "Google India Pvt Ltd",
      employer_tan: "DELG09876C",
      gross_salary: 1500000, perquisites: 200000, profits_in_lieu: 0,
      hra_exemption: 96000, lta_exemption: 0, other_exemptions: 0,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 185000, tds_deposited: 185000,
      epf_contribution: 72000, ppf_contribution: 0, elss_investment: 100000,
      life_insurance: 0, nps_additional: 0, home_loan_principal: 0,
      "80d_self": 15000, "80d_parents": 0, home_loan_interest: 0,
    },
    ais: {
      interest_entries: [
        { payer_name: "HDFC Bank", interest_amount: 25000, tds_deducted: 2500, type: "fd" },
      ],
      dividend_entries: [
        { payer_name: "TCS Ltd", amount: 12000, tds_deducted: 0 },
      ],
      capital_gains_entries: [
        { type: "equity", sale_value: 800000, purchase_value: 550000, gain: 250000 },
      ]
    }
  },
  fd_interest: {
    form16: {
      employer_name: "TCS Ltd",
      employer_tan: "MUMT05432A",
      gross_salary: 1000000, perquisites: 0, profits_in_lieu: 0,
      hra_exemption: 72000, lta_exemption: 0, other_exemptions: 0,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 80000, tds_deposited: 80000,
      epf_contribution: 60000, ppf_contribution: 50000, elss_investment: 0,
      life_insurance: 15000, nps_additional: 0, home_loan_principal: 0,
      "80d_self": 18000, "80d_parents": 0, home_loan_interest: 0,
    },
    ais: {
      interest_entries: [
        { payer_name: "HDFC Bank", interest_amount: 65000, tds_deducted: 6500, type: "fd" },
        { payer_name: "ICICI Bank", interest_amount: 42000, tds_deducted: 4200, type: "fd" },
        { payer_name: "SBI", interest_amount: 15000, tds_deducted: 0, type: "savings" },
      ],
      dividend_entries: [],
      capital_gains_entries: []
    }
  },
  multi_income: {
    form16: {
      employer_name: "Amazon India Pvt Ltd",
      employer_tan: "HYDA11111E",
      gross_salary: 2500000, perquisites: 100000, profits_in_lieu: 0,
      hra_exemption: 180000, lta_exemption: 50000, other_exemptions: 20000,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 350000, tds_deposited: 350000,
      epf_contribution: 150000, ppf_contribution: 150000, elss_investment: 0,
      life_insurance: 30000, nps_additional: 50000, home_loan_principal: 0,
      "80d_self": 25000, "80d_parents": 50000, home_loan_interest: 0,
    },
    ais: {
      interest_entries: [
        { payer_name: "Kotak Bank", interest_amount: 35000, tds_deducted: 3500, type: "fd" },
        { payer_name: "SBI", interest_amount: 9800, tds_deducted: 0, type: "savings" },
      ],
      dividend_entries: [
        { payer_name: "Infosys Ltd", amount: 15000, tds_deducted: 0 },
        { payer_name: "HDFC Bank", amount: 8000, tds_deducted: 0 },
        { payer_name: "Asian Paints", amount: 5500, tds_deducted: 0 },
      ],
      capital_gains_entries: []
    }
  },
  home_loan: {
    form16: {
      employer_name: "Microsoft India",
      employer_tan: "HYDM22222D",
      gross_salary: 2000000, perquisites: 0, profits_in_lieu: 0,
      hra_exemption: 0, lta_exemption: 0, other_exemptions: 0,
      standard_deduction: 75000, professional_tax: 2400, entertainment_allowance: 0,
      tds_deducted: 280000, tds_deposited: 280000,
      epf_contribution: 120000, ppf_contribution: 150000, elss_investment: 50000,
      life_insurance: 20000, nps_additional: 50000, home_loan_principal: 100000,
      "80d_self": 25000, "80d_parents": 25000, home_loan_interest: 200000,
    },
    ais: {
      interest_entries: [
        { payer_name: "Axis Bank", interest_amount: 18000, tds_deducted: 0, type: "savings" },
      ],
      dividend_entries: [],
      capital_gains_entries: []
    }
  },
};

function loadTaxTestPreset(presetName) {
  const preset = TAX_TEST_PRESETS[presetName];
  if (!preset) return;

  const f = preset.form16;
  $('tt-employer-name').value = f.employer_name || '';
  $('tt-employer-tan').value = f.employer_tan || '';
  $('tt-gross-salary').value = _fmtInr(f.gross_salary);
  $('tt-perquisites').value = _fmtInr(f.perquisites);
  $('tt-profits-in-lieu').value = _fmtInr(f.profits_in_lieu);
  $('tt-hra-exemption').value = _fmtInr(f.hra_exemption);
  $('tt-lta-exemption').value = _fmtInr(f.lta_exemption);
  $('tt-other-exemptions').value = _fmtInr(f.other_exemptions);
  $('tt-standard-deduction').value = _fmtInr(f.standard_deduction);
  $('tt-professional-tax').value = _fmtInr(f.professional_tax);
  $('tt-entertainment-allowance').value = _fmtInr(f.entertainment_allowance);
  $('tt-tds-deducted').value = _fmtInr(f.tds_deducted);
  $('tt-tds-deposited').value = _fmtInr(f.tds_deposited);
  $('tt-epf').value = _fmtInr(f.epf_contribution);
  $('tt-ppf').value = _fmtInr(f.ppf_contribution);
  $('tt-elss').value = _fmtInr(f.elss_investment);
  $('tt-lic').value = _fmtInr(f.life_insurance);
  $('tt-nps').value = _fmtInr(f.nps_additional);
  $('tt-hlp').value = _fmtInr(f.home_loan_principal);
  $('tt-80d-self').value = _fmtInr(f['80d_self']);
  $('tt-80d-parents').value = _fmtInr(f['80d_parents']);
  $('tt-hli').value = _fmtInr(f.home_loan_interest);

  // Populate AIS entries
  const ais = preset.ais;
  $('tt-ais-interest-entries').innerHTML = '';
  $('tt-ais-dividend-entries').innerHTML = '';
  $('tt-ais-cg-entries').innerHTML = '';

  (ais.interest_entries || []).forEach(e => addAISInterestRow(e));
  (ais.dividend_entries || []).forEach(e => addAISDividendRow(e));
  (ais.capital_gains_entries || []).forEach(e => addAISCGRow(e));

  $('tt-ais-advance-tax').value = _fmtInr(ais.advance_tax_paid);
  $('tt-ais-self-tax').value = _fmtInr(ais.self_assessment_tax_paid);

  showToast(`Loaded preset: ${presetName.replace(/_/g, ' ')}`);
}

// --- AIS Row Builders ---
function addAISInterestRow(data) {
  const container = $('tt-ais-interest-entries');
  const row = document.createElement('div');
  row.className = 'grid grid-cols-5 gap-2 items-end';
  row.innerHTML = `
    <div><label class="text-[9px] text-gray-400 block">Payer</label><input type="text" value="${data?.payer_name || ''}" class="tt-ais-int-payer w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">Amount (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.interest_amount)}" class="tt-ais-int-amount w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">TDS (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.tds_deducted)}" class="tt-ais-int-tds w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">Type</label><select class="tt-ais-int-type w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"><option value="savings" ${data?.type==='savings'?'selected':''}>Savings</option><option value="fd" ${data?.type==='fd'?'selected':''}>FD</option><option value="rd" ${data?.type==='rd'?'selected':''}>RD</option></select></div>
    <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 text-xs pb-1.5">✕</button>
  `;
  container.appendChild(row);
}

function addAISDividendRow(data) {
  const container = $('tt-ais-dividend-entries');
  const row = document.createElement('div');
  row.className = 'grid grid-cols-4 gap-2 items-end';
  row.innerHTML = `
    <div><label class="text-[9px] text-gray-400 block">Payer</label><input type="text" value="${data?.payer_name || ''}" class="tt-ais-div-payer w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">Amount (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.amount)}" class="tt-ais-div-amount w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">TDS (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.tds_deducted)}" class="tt-ais-div-tds w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 text-xs pb-1.5">✕</button>
  `;
  container.appendChild(row);
}

function addAISCGRow(data) {
  const container = $('tt-ais-cg-entries');
  const row = document.createElement('div');
  row.className = 'grid grid-cols-5 gap-2 items-end';
  row.innerHTML = `
    <div><label class="text-[9px] text-gray-400 block">Type</label><select class="tt-ais-cg-type w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"><option value="equity" ${data?.type==='equity'?'selected':''}>Equity</option><option value="mf" ${data?.type==='mf'?'selected':''}>MF</option><option value="property" ${data?.type==='property'?'selected':''}>Property</option></select></div>
    <div><label class="text-[9px] text-gray-400 block">Sale Value (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.sale_value)}" class="tt-ais-cg-sale w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">Purchase (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.purchase_value)}" class="tt-ais-cg-purchase w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <div><label class="text-[9px] text-gray-400 block">Gain (₹)</label><input type="text" placeholder="₹" value="${_fmtInr(data?.gain)}" class="tt-ais-cg-gain w-full px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-lg text-[11px]"></div>
    <button type="button" onclick="this.parentElement.remove()" class="text-red-400 hover:text-red-600 text-xs pb-1.5">✕</button>
  `;
  container.appendChild(row);
}

// --- Collect & Submit ---
function _collectTaxTestData() {
  function _ttVal(id) { return parseFloat(($(id).value || '0').replace(/[^0-9]/g, '')) || 0; }
  const form16 = {
    employer_name: $('tt-employer-name').value,
    employer_tan: $('tt-employer-tan').value,
    gross_salary: _ttVal('tt-gross-salary'),
    perquisites: _ttVal('tt-perquisites'),
    profits_in_lieu: _ttVal('tt-profits-in-lieu'),
    hra_exemption: _ttVal('tt-hra-exemption'),
    lta_exemption: _ttVal('tt-lta-exemption'),
    other_exemptions: _ttVal('tt-other-exemptions'),
    standard_deduction: _ttVal('tt-standard-deduction'),
    professional_tax: _ttVal('tt-professional-tax'),
    entertainment_allowance: _ttVal('tt-entertainment-allowance'),
    tds_deducted: _ttVal('tt-tds-deducted'),
    tds_deposited: _ttVal('tt-tds-deposited'),
    epf_contribution: _ttVal('tt-epf'),
    ppf_contribution: _ttVal('tt-ppf'),
    elss_investment: _ttVal('tt-elss'),
    life_insurance: _ttVal('tt-lic'),
    nps_additional: _ttVal('tt-nps'),
    home_loan_principal: _ttVal('tt-hlp'),
    self_premium: _ttVal('tt-80d-self'),
    parents_premium: _ttVal('tt-80d-parents'),
    home_loan_interest: _ttVal('tt-hli'),
  };

  // Collect AIS interest entries
  const interestRows = $('tt-ais-interest-entries').children;
  const interest_entries = Array.from(interestRows).map(row => ({
    payer_name: row.querySelector('.tt-ais-int-payer').value,
    interest_amount: parseFloat((row.querySelector('.tt-ais-int-amount').value || '0').replace(/[^0-9]/g, '')) || 0,
    tds_deducted: parseFloat((row.querySelector('.tt-ais-int-tds').value || '0').replace(/[^0-9]/g, '')) || 0,
    type: row.querySelector('.tt-ais-int-type').value,
  }));

  // Collect AIS dividend entries
  const divRows = $('tt-ais-dividend-entries').children;
  const dividend_entries = Array.from(divRows).map(row => ({
    payer_name: row.querySelector('.tt-ais-div-payer').value,
    amount: parseFloat((row.querySelector('.tt-ais-div-amount').value || '0').replace(/[^0-9]/g, '')) || 0,
    tds_deducted: parseFloat((row.querySelector('.tt-ais-div-tds').value || '0').replace(/[^0-9]/g, '')) || 0,
  }));

  // Collect AIS capital gains entries
  const cgRows = $('tt-ais-cg-entries').children;
  const capital_gains_entries = Array.from(cgRows).map(row => ({
    type: row.querySelector('.tt-ais-cg-type').value,
    sale_value: parseFloat((row.querySelector('.tt-ais-cg-sale').value || '0').replace(/[^0-9]/g, '')) || 0,
    purchase_value: parseFloat((row.querySelector('.tt-ais-cg-purchase').value || '0').replace(/[^0-9]/g, '')) || 0,
    gain: parseFloat((row.querySelector('.tt-ais-cg-gain').value || '0').replace(/[^0-9]/g, '')) || 0,
  }));

  function _ttVal2(id) { return parseFloat(($(id).value || '0').replace(/[^0-9]/g, '')) || 0; }

  const ais = {
    salary_entries: [{
      employer_name: form16.employer_name,
      employer_tan: form16.employer_tan,
      amount_paid: form16.gross_salary,
      tds_deducted: form16.tds_deducted,
    }],
    interest_entries,
    dividend_entries,
    capital_gains_entries,
    advance_tax_paid: _ttVal2('tt-ais-advance-tax'),
    self_assessment_tax_paid: _ttVal2('tt-ais-self-tax'),
  };

  return { form16, ais };
}

async function taxTestSeedOnly() {
  const data = _collectTaxTestData();
  const resultEl = $('tt-result');
  const jsonEl = $('tt-result-json');

  try {
    const res = await fetch('/dev/tax-seed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const result = await res.json();
    resultEl.classList.remove('hidden');
    jsonEl.textContent = JSON.stringify(result, null, 2);
    showToast('Tax data seeded — visit /app/tax to see it');
  } catch(e) {
    resultEl.classList.remove('hidden');
    jsonEl.textContent = 'Error: ' + e.message;
  }
}

async function taxTestSeedAndCompute() {
  const data = _collectTaxTestData();
  const resultEl = $('tt-result');
  const jsonEl = $('tt-result-json');

  try {
    // Step 1: Seed data
    const seedRes = await fetch('/dev/tax-seed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const seedResult = await seedRes.json();

    if (seedResult.status !== 'ok') {
      resultEl.classList.remove('hidden');
      jsonEl.textContent = 'Seed failed: ' + JSON.stringify(seedResult, null, 2);
      return;
    }

    // Step 2: Compute tax
    const computeRes = await fetch('/tax/compute/2026-27', { method: 'POST' });
    const computeResult = await computeRes.json();

    resultEl.classList.remove('hidden');
    jsonEl.textContent = JSON.stringify(computeResult, null, 2);
    showToast('Tax seeded & computed — check /app/tax for full view');
  } catch(e) {
    resultEl.classList.remove('hidden');
    jsonEl.textContent = 'Error: ' + e.message;
  }
}

async function taxTestReset() {
  if (!confirm('Reset all tax data for dev user?')) return;
  try {
    const res = await fetch('/dev/tax-reset', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    const result = await res.json();
    $('tt-result').classList.remove('hidden');
    $('tt-result-json').textContent = JSON.stringify(result, null, 2);
    showToast('Tax data cleared');
  } catch(e) {
    showToast('Reset failed: ' + e.message);
  }
}

// --- Init ---
(function init() {
  // Add one default interest row so the form isn't empty
  if ($('tt-ais-interest-entries').children.length === 0) {
    addAISInterestRow();
  }

  // Format ₹ inputs with Indian commas on load
  document.querySelectorAll('input[placeholder="₹"]').forEach(el => {
    if (el.value && el.value !== '0') _fmtInrLive(el);
  });
})();
