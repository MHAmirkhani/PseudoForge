// Optional live test: install Playwright and @axe-core/playwright externally.
// PF_WEB_BASE_URL points at serve-local.sh; PF_CHROME_BIN is optional.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {AxeBuilder} = require('@axe-core/playwright');

(async () => {
  const browser = await chromium.launch({headless: true, ...(process.env.PF_CHROME_BIN ? {executablePath: process.env.PF_CHROME_BIN} : {})});
  try {
    const base = process.env.PF_WEB_BASE_URL || 'http://127.0.0.1:8080';
    const context = await browser.newContext({viewport: {width: 1280, height: 900}});
    const page = await context.newPage();
    page.setDefaultTimeout(45000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/customize/');
    await page.locator('#custom-engine').waitFor();
    assert.equal(await page.locator('#custom-engine').inputValue(), 'ld1');
    await page.selectOption('#custom-engine', 'oncvpsp');
    assert.equal(await page.locator('#custom-profile').inputValue(), 'sg15');
    assert.equal(await page.locator('#control-core_hole').count(), 0);
    assert.equal(await page.locator('#control-extra_projectors').count(), 0);
    await page.fill('#control-channel_radii', 's:1.9 p:2.0');
    await page.selectOption('#control-nlcc', 'off');
    await page.fill('#control-lloc', '4');
    await page.fill('#control-rcloc', '1.8');
    await page.fill('#native-qcut-s', '5.12');
    await page.getByRole('button', {name: 'Build command', exact: true}).click();
    await page.locator('#custom-command').waitFor();
    const command = await page.locator('#custom-command').innerText();
    assert.match(command, /--channel-rc s:1.9/);
    assert.match(command, /--channel-rc p:2.0/);
    assert.match(command, /--nlcc off/);
    assert.match(command, /--engine oncvpsp/);
    assert.match(command, /(?:--profile|-p) sg15/);
    assert.match(command, /--engine-option qcut.s=5.12/);
    assert.match(command, /--no-autofix/);
    await page.locator('#custom-manual-command').waitFor();
    const manual = await page.locator('#custom-manual-command').innerText();
    assert.equal(await page.getByRole('button', {name: 'Copy manual workflow'}).isVisible(), true);
    assert.match(manual, /^pseudoforge prepare/);
    const importCommand = manual.split('# Edit files')[1];
    assert.match(importCommand, /--params .\/native-inputs\/inputs/);
    assert.match(importCommand, /--no-autofix/);
    assert.doesNotMatch(importCommand, /--channel-rc|--rcut-scale|--engine-option/);
    await page.selectOption('#custom-engine', 'gth');
    assert.equal(await page.locator('#custom-format').inputValue(), 'gth');
    assert.equal(await page.locator('#custom-refit').isVisible(), true);
    await page.fill('#native-fit-eigenvalue_weight', '1.1');
    await page.getByRole('button', {name: 'Build command', exact: true}).click();
    await page.locator('#custom-manual-command').waitFor();
    assert.match(await page.locator('#custom-command').innerText(), /--refit/);
    await page.selectOption('#custom-engine', 'fhi98pp');
    assert.equal(await page.locator('#custom-xc').inputValue(), 'pw');
    assert.equal(await page.locator('#custom-format').inputValue(), 'cpi');
    assert.equal(await page.locator('#custom-refit').isVisible(), false);
    await page.selectOption('#custom-engine', 'adpack');
    assert.equal(await page.locator('#custom-rel').inputValue(), 'full');
    assert.equal(await page.locator('#custom-format').inputValue(), 'openmx');
    await page.selectOption('#custom-engine', 'atompaw');
    await page.selectOption('#native-paw-semicore_s', 'on');
    await page.selectOption('#native-paw-semicore_p', 'on');
    await page.getByRole('button', {name: 'Build command', exact: true}).click();
    await page.locator('#custom-command').waitFor();
    assert.match(await page.locator('#custom-command').innerText(), /--engine-option paw\.semicore_s=on/);
    assert.match(await page.locator('#custom-command').innerText(), /--engine-option paw\.semicore_p=on/);
    await page.selectOption('#custom-xc', 'r2scan');
    assert.equal(await page.locator('#custom-rel').inputValue(), 'nonrel');
    assert.notEqual(await page.locator('#custom-format').inputValue(), 'upf');
    await page.selectOption('#custom-engine', 'ld1');
    assert.equal(await page.locator('#custom-command').count(), 0);
    assert.equal(await page.locator('#control-core_hole').count(), 1);
    await page.selectOption('#custom-family', 'paw');
    assert.equal(await page.locator('#control-which_augfun').count(), 1);
    const violations = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
    assert.deepEqual(violations.violations.map(v => v.id), [], 'custom form accessibility');

    await page.goto(base + '/design/');
    await page.locator('#design-protocol').waitFor();
    await page.fill('#design-protocol', '{');
    assert.equal(await page.getByRole('button', {name: 'Download protocol'}).isDisabled(), true);
    const automatic = {schema_version: 1, portfolio: {families: ['nc']}, benchmarks: [{split: 'train'}, {split: 'test'}]};
    await page.fill('#design-protocol', JSON.stringify(automatic));
    assert.equal(await page.getByRole('button', {name: 'Download protocol'}).isEnabled(), true);
    await page.fill('#design-protocol', JSON.stringify({...automatic, candidates: [{id: 'example'}]}));
    assert.equal(await page.getByRole('button', {name: 'Download protocol'}).isDisabled(), true);
    await page.fill('#design-protocol', JSON.stringify({schema_version: 1, candidates: [{id: 'example'}], benchmarks: [{split: 'train'}, {split: 'test'}]}));
    assert.equal(await page.getByRole('button', {name: 'Download protocol'}).isEnabled(), true);
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', {name: 'Download protocol'}).click();
    assert.equal((await downloadPromise).suggestedFilename(), 'protocol.json');
    const uploadedReport = page.locator('#design-report-file');
    await uploadedReport.setInputFiles({name: 'invalid-report.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({schema_version: 1, results: [null]}))});
    await page.locator('#design-results').getByText('Choose a PseudoForge design report with candidate IDs.').waitFor();
    assert.equal(await page.getByRole('button', {name: 'Download protocol'}).isEnabled(), true);
    await uploadedReport.setInputFiles({name: 'oversized-report.json', mimeType: 'application/json',
      buffer: Buffer.alloc(32 * 1024 * 1024 + 1, ' ')});
    await page.locator('#design-results').getByText('Choose a JSON file no larger than 32 MiB.').waitFor();
    const report = {schema_version: 1, selected: 'fixture', meets_reference_constraints: false,
      checkpoint: {version: 1, phase: 'heldout', paused: true},
      search: {strategy: 'adaptive', training_core_hours: 0.05, trial_order: ['fixture']},
      portfolio: {included: [{engine: 'oncvpsp', family: 'nc', profile: 'sg15'}],
        excluded: [{engine: 'gth', family: 'nc', reason: 'No UPF route'}]},
      resource_accounting: {training_trial_cpu_seconds: 20.5, training_elapsed_core_hours: 0.01},
      reference_kinds: ['synthetic-test'], pareto: [], test: {passes: false, convergence: {passes: false}},
      results: [{id: '<img src=x onerror=alert(1)>', status: 'evaluated', training: {
        passes: false, cost_seconds: 1, worst_normalized_error: 0.2,
        convergence: {passes: false, levels: [{from_base: {worst_normalized_drift: 1.5}}]}
      }}]};
    await uploadedReport.setInputFiles({name: 'report.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(report))});
    await page.getByText('Synthetic test data: these results are not a physical verification.', {exact: true}).waitFor();
    assert.equal(await page.locator('#design-results img').count(), 0);
    assert.match(await page.locator('#design-results').innerText(), /<img src=x/);
    assert.equal(await page.getByRole('columnheader', {name: 'Numerical stability'}).count(), 1);
    assert.equal(await page.getByRole('cell', {name: 'Rejected', exact: true}).count(), 1);
    assert.equal(await page.getByRole('cell', {name: 'Failed · drift/limit 1.500', exact: true}).count(), 1);
    assert.equal(await page.getByText('Held-out numerical stability failed.', {exact: true}).count(), 1);
    assert.equal(await page.getByText('Held-out evaluation paused. Resume from the local output directory.', {exact: true}).isVisible(), true);
    await page.getByText('Engine discovery', {exact: true}).click();
    assert.equal(await page.getByText('Included: oncvpsp / nc (sg15)', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('gth / nc · No UPF route', {exact: true}).isVisible(), true);
    await page.getByText('Search allocation and budget', {exact: true}).click();
    assert.equal(await page.getByText('Measured training CPU time: 20.50 s', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('Local training budget: 0.05 core-hours', {exact: true}).isVisible(), true);
    const paired = {...report, outcome: 'baseline_qualified', reference_kinds: ['all-electron'],
      checkpoint: {version: 1, phase: 'complete'},
      baseline: {id: 'stock', qualified: true, test: {passes: true}},
      recommended: {id: 'stock', scope: 'qualification_cases', project: 'stock',
        candidate: {engine: 'oncvpsp', family: 'nc', profile: 'sg15'}, pseudo_sha256: {'O.UPF': 'sample'}}};
    await uploadedReport.setInputFiles({name: 'paired.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(paired))});
    await page.getByText('Declared baseline stock · qualified on the same held-out cases.', {exact: true}).waitFor();
    await page.getByText('Recommended potential stock · qualified on the supplied cases.', {exact: true}).waitFor();
    assert.equal(await page.getByText('stock/pseudos/O.UPF', {exact: true}).isVisible(), true);
    const native = {mode: 'native-screen', version: 1, arms: [{engine: 'adpack', family: 'nc', format: 'openmx',
      atomic_comparison: {selected: 'probe-01', screening_reduction_percent: 4.27},
      trials: [{id: 'probe-01', status: 'generated', options: {engine_options: ['grid.num=12000']},
        output: 'adpack-nc/probe-01/pseudos/He.vps'}]}]};
    await uploadedReport.setInputFiles({name: 'native-screen.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(native))});
    await page.getByText('adpack / nc (openmx) · 1/1 generated', {exact: true}).click();
    assert.equal(await page.getByText('Matched atomic error reduction: 4.27% · probe-01', {exact: true}).isVisible(), true);
    assert.match(await page.locator('#design-results').innerText(), /grid.num=12000/);
    const trial = {id: 'probe-01', status: 'generated', output: 'oncvpsp-nc/probe-01/pseudos/Si.UPF',
      material_training: {failure_stage: 'reference_failed'}};
    const measured = {...trial, engine: 'oncvpsp', family: 'nc', audit: {passes: true},
      comparison_to_stock: {status: 'improved', reduction_percent: 10}};
    const tuned = {mode: 'native-screen', version: 1, joint_search: true, stop_reason: 'trial limit reached',
      checkpoint: {version: 1, phase: 'training', paused: true, active: {id: 'oncvpsp/nc:probe-02'}},
      selection_objective: 'pareto',
      consumers: {upf: {consumer: 'qe', available: true}},
      material_reference: {description: 'fixture'}, material_recommendations: [measured],
      overall_material_recommendation: measured,
      pareto: {
        non_comparability_note: 'Cohorts match formulation, valence, and consumer.',
        cohorts: [{cohort: {family: 'nc', valence_electrons: 4, consumer: 'qe', comparator_mode: 'cutoff'},
          selected_engine: 'oncvpsp', selected_id: 'probe-01', frontier_ids: ['probe-01']}],
        cross_cohort_material: {
          validity_domain: {note: 'Gauge-invariant relative AE deviations.', formulations_included: ['nc'], consumers_included: ['qe'], distinct_valences: [4]},
          selected_engine: 'oncvpsp', selected_family: 'nc', selected_id: 'probe-01', frontier_ids: ['probe-01'],
        },
      },
      arms: [{engine: 'oncvpsp', family: 'nc', format: 'upf', trials: [trial],
        optimization: {state: 'budget limited', best_measured: trial.id,
          resolution_stop: {reason: 'plateau converged'}},
        material_selection: measured}]};
    await uploadedReport.setInputFiles({name: 'tuned.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(tuned))});
    await page.getByText('oncvpsp / nc (upf) · 1/1 generated', {exact: true}).click();
    assert.equal(await page.getByText('Joint search paused. Resume from the local output directory.', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('Selection objective: pareto', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('Consumers: upf → qe (available)', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('trial limit reached', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('Overall material selection · oncvpsp · nc · oncvpsp-nc/probe-01/pseudos/Si.UPF', {exact: true}).isVisible(), true);
    await page.getByText('Cohorts and Pareto ranking', {exact: true}).click();
    assert.equal(await page.getByText(/Cross-cohort selection: oncvpsp\/nc probe-01/).isVisible(), true);
    assert.equal(await page.getByText('budget limited · probe-01', {exact: true}).isVisible(), true);
    assert.equal(await page.getByText('Resolution stop: plateau converged', {exact: true}).isVisible(), true);
    assert.match(await page.locator('#design-results').innerText(), /reference_failed/);
    assert.equal(await page.getByText(/10\.00% lower error than stock/).isVisible(), true);
    const designViolations = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
    assert.deepEqual(designViolations.violations.map(v => v.id), [], 'design page accessibility');
    const refReport = {schema_version: 1, mode: 'material-reference', provider: 'elk',
      target: {element: 'Si', xc: 'pbe', relativity: 'full'}, protocol: 'material-inputs/protocol.json',
      provider_evidence: 'material-inputs/elk/metadata.json'};
    await uploadedReport.setInputFiles({name: 'reference.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(refReport))});
    await page.getByText('Elk · Si · pbe · full', {exact: true}).waitFor();
    assert.equal(await page.getByText('Raw solver evidence: material-inputs/elk/metadata.json', {exact: true}).isVisible(), true);
    for (const route of ['/customize/', '/design/', '/repair/']) {
      await page.setViewportSize({width: 390, height: 844});
      await page.goto(base + route);
      const sel = route === '/customize/' ? '#custom-engine' : (route === '/design/' ? '#design-protocol' : '#repair-app');
      await page.locator(sel).waitFor();
      const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
      assert.ok(widths[0] <= widths[1], `horizontal overflow on ${route}: ${widths}`);
    }
    assert.deepEqual(errors, []);
    console.log('PASS: native controls, command effects, engine changes, protocol export, report scope, native report rendering, mobile layout and WCAG checks.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
