'use strict';

document.addEventListener('DOMContentLoaded', () => {
  const host = document.getElementById('design-app');
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const intro = make('p', 'Start from an element using the ACWF all-electron reference, or supply your own protocol.');
  const guide = make('a', 'Protocol format and worked example'); guide.href = '/docs/how-to/reference-design/';
  const custom = make('a', 'Explore engine-specific physics controls'); custom.href = '/customize/';
  const automatic = make('section');
  automatic.append(make('h2', 'Start from an element'),
    make('p', 'Run locally to discover compatible engines and tune them without authoring JSON. Scalar PBE can use the pinned ACWF all-electron reference; other regimes can use Elk or a matched protocol.'),
    make('pre', 'pseudoforge design --discover-engines --target Fe --xc pbesol --rel full --families nc\npseudoforge design --safe-controls --engines ld1,oncvpsp\npseudoforge design --target Si --optimize -o si-design\npseudoforge design --target Fe --xc pbesol --rel full --families nc --valence 16 --optimize --cores 6 --stop-on-pass -o fe-design\npseudoforge design --target Si --material-reference reference.json -o si-custom'));
  const editor = make('section'); editor.append(make('h2', 'Use a custom protocol'));
  const uploadLabel = make('label', 'Load a protocol JSON file');
  const upload = make('input'); upload.type = 'file'; upload.accept = '.json,application/json'; upload.id = 'design-protocol-file';
  uploadLabel.append(upload);
  const label = make('label', 'Protocol JSON'); label.htmlFor = 'design-protocol';
  const textarea = make('textarea'); textarea.id = 'design-protocol'; textarea.rows = 14; textarea.spellcheck = false;
  textarea.placeholder = 'Paste your protocol or load one from a file. Reference values must come from your cited calculations.';
  const notice = make('p', '', 'hint'); notice.setAttribute('aria-live', 'polite');
  const save = make('button', 'Download protocol', 'btn'); save.type = 'button'; save.disabled = true;
  const validate = () => {
    save.disabled = true;
    try {
      const protocol = JSON.parse(textarea.value);
      if (!protocol || protocol.schema_version !== 1 || !Array.isArray(protocol.benchmarks)) throw new Error('Expected schema_version 1 and benchmarks.');
      const manual = Array.isArray(protocol.candidates) && protocol.candidates.length > 0;
      const automatic = !!protocol.portfolio && Array.isArray(protocol.portfolio.families);
      if (manual === automatic || !protocol.benchmarks.some(c => c.split === 'train') || !protocol.benchmarks.some(c => c.split === 'test')) throw new Error('Include candidates or an automatic portfolio, plus separate train and test cases.');
      notice.textContent = 'JSON structure checked. Run the local --plan command for complete physics, path and reference validation.';
      save.disabled = false;
    } catch (error) { notice.textContent = textarea.value.trim() ? error.message : 'Your data stays in this browser.'; }
  };
  const read = async (input, handler, showError, maxMiB = 2) => {
    const file = input.files[0];
    if (!file) return;
    try {
      if (file.size > maxMiB * 1024 * 1024) throw new Error(`Choose a JSON file no larger than ${maxMiB} MiB.`);
      const text = await file.text();
      if (input.files[0] === file) handler(text);
    } catch (error) {
      if (input.files[0] === file) showError(error.message);
    }
  };
  upload.addEventListener('change', () => read(upload, text => {
    textarea.value = text;
    validate();
  }, message => { notice.textContent = message; }));
  textarea.addEventListener('input', validate);
  save.addEventListener('click', () => {
    validate(); if (save.disabled) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(JSON.parse(textarea.value), null, 2) + '\n'], {type: 'application/json'}));
    const link = make('a'); link.href = url; link.download = 'protocol.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  editor.append(uploadLabel, label, textarea, notice, save,
    make('pre', 'pseudoforge design protocol.json --plan -o design-plan\npseudoforge design protocol.json --pw /path/to/pw.x -o design-run\npseudoforge design --status -o design-run\npseudoforge design --resume -o design-run'));
  const results = make('section'); results.append(make('h2', 'Inspect a run'));
  const reportLabel = make('label', 'Load report.json, native-screen.json or reference.json');
  const reportFile = make('input'); reportFile.type = 'file'; reportFile.accept = '.json,application/json'; reportFile.id = 'design-report-file';
  reportLabel.append(reportFile);
  const view = make('div'); view.id = 'design-results'; view.setAttribute('aria-live', 'polite');
  const providers = {elk: 'Elk', acwf: 'ACWF', import: 'Imported protocol'};
  const nativeOutcomes = {
    cutoff_qualified: 'Numerical cutoff audit passed',
    native_screened: 'Atomic screening completed',
    generated: 'Artifact generated',
    no_verified_candidate: 'No candidate qualified',
  };
  const renderReference = report => {
    if (!Object.hasOwn(providers, report.provider) || typeof report.target?.element !== 'string') {
      throw new Error('Choose a PseudoForge reference report.');
    }
    const provider = providers[report.provider];
    view.replaceChildren(make('p', `${provider} · ${report.target.element} · ${report.target.xc} · ${report.target.relativity}`));
    if (report.protocol) view.append(make('p', `Archived protocol: ${report.protocol}`));
    if (report.provider_evidence) view.append(make('p', `Raw solver evidence: ${report.provider_evidence}`));
    if (report.plan_only) view.append(make('p', 'Reference preview. No Elk calculations were performed.', 'hint'));
  };
  const renderNative = report => {
    if (report.version !== 1 || !Array.isArray(report.arms)
        || !report.arms.every(arm => arm && typeof arm.engine === 'string' && typeof arm.family === 'string')) {
      throw new Error('Choose a PseudoForge native screen report with engine and formulation pairs.');
    }
    view.replaceChildren(make('p', report.plan_only ? 'Native generation plan'
      : report.stocks_only ? 'Default and requested manual recipes'
        : report.joint_search ? 'Joint parameter search' : 'Native atomic screening'));
    if (Object.hasOwn(nativeOutcomes, report.outcome)) {
      view.append(make('p', nativeOutcomes[report.outcome]));
    }
    const ref = report.material_reference || report.material_reference_plan;
    if (ref && Object.hasOwn(providers, ref.provider)) {
      view.append(make('p', `All-electron reference: ${providers[ref.provider]}${report.plan_only ? ' (preview)' : ''}`, 'hint'));
    }
    const checkpoint = report.checkpoint;
    if (checkpoint?.version === 1 && checkpoint.paused) {
      view.append(make('p', 'Joint search paused. Resume from the local output directory.', 'hint'));
      if (typeof checkpoint.active?.id === 'string') view.append(make('p', `Active trial: ${checkpoint.active.id}`, 'hint'));
    }
    if (typeof report.selection_objective === 'string') {
      view.append(make('p', `Selection objective: ${report.selection_objective}`, 'hint'));
    }
    const consumerEntries = Object.entries(report.consumers || {})
      .filter(([, entry]) => entry && typeof entry.consumer === 'string')
      .map(([fmt, entry]) => `${fmt} → ${entry.consumer} (${entry.available ? 'available' : 'unavailable'})`);
    if (consumerEntries.length) {
      view.append(make('p', `Consumers: ${consumerEntries.join(', ')}`, 'hint'));
    }
    if (report.joint_search && !report.plan_only) {
      if (report.stop_reason) view.append(make('p', report.stop_reason));
      const verified = report.verified_material_finalists || report.material_recommendations;
      for (const candidate of Array.isArray(verified) ? verified : []) {
        if (typeof candidate?.output !== 'string') continue;
        view.append(make('p', ['Material audit passed', candidate.engine, candidate.family, candidate.output].join(' · '), 'success'));
      }
      const overall = report.overall_material_recommendation;
      if (overall && typeof overall.engine === 'string') {
        view.append(make('p', ['Overall material selection', overall.engine, overall.family, overall.output].filter(Boolean).join(' · '), 'success'));
      }
      for (const candidate of Array.isArray(report.recommendations) ? report.recommendations : []) {
        if (typeof candidate?.output !== 'string') continue;
        view.append(make('p', ['QE cutoff audit passed', candidate.engine, candidate.family, candidate.output].join(' · '), 'success'));
      }
      if (report.material_reference_unavailable) {
        view.append(make('p', `Material reference unavailable · ${report.material_reference_unavailable}`, 'hint'));
      }
      if (report.material_reference && !report.material_recommendations?.length) {
        view.append(make('p', 'No locked candidate passed the independent material audit.', 'hint'));
      }
      if (report.comparison_unavailable) view.append(make('p', report.comparison_unavailable, 'hint'));
    }
    if (report.joint_search && report.transfer_enabled === false) {
      view.append(make('p', 'Transfers disabled for this search.', 'hint'));
    }
    const pareto = report.pareto;
    if (pareto && ((Array.isArray(pareto.cohorts) && pareto.cohorts.length) || pareto.cross_cohort_material)) {
      const pDetails = make('details');
      pDetails.append(make('summary', 'Cohorts and Pareto ranking'));
      if (typeof pareto.non_comparability_note === 'string') {
        pDetails.append(make('p', pareto.non_comparability_note, 'hint'));
      }
      for (const cohortWrap of Array.isArray(pareto.cohorts) ? pareto.cohorts : []) {
        const c = cohortWrap?.cohort;
        if (!c) continue;
        const label = [c.family, c.valence_electrons != null ? `Z=${c.valence_electrons}` : '', c.consumer, c.comparator_mode].filter(Boolean).join(' · ');
        const frontier = Array.isArray(cohortWrap.frontier_ids) ? cohortWrap.frontier_ids.join(', ') : '';
        pDetails.append(make('p', `${label}: selected ${cohortWrap.selected_engine}/${cohortWrap.selected_id} · frontier [${frontier}]`));
      }
      const cross = pareto.cross_cohort_material;
      if (cross) {
        const vd = cross.validity_domain;
        if (typeof vd?.note === 'string') pDetails.append(make('p', `Cross-cohort material domain: ${vd.note}`, 'hint'));
        if (vd) {
          const scope = [
            Array.isArray(vd.formulations_included) ? `formulations: ${vd.formulations_included.join(', ')}` : '',
            Array.isArray(vd.consumers_included) ? `consumers: ${vd.consumers_included.join(', ')}` : '',
            Array.isArray(vd.distinct_valences) ? `Z: ${vd.distinct_valences.join(', ')}` : '',
          ].filter(Boolean).join(' · ');
          if (scope) pDetails.append(make('p', scope, 'hint'));
        }
        if (cross.selected_id) {
          const frontier = Array.isArray(cross.frontier_ids) ? cross.frontier_ids.join(', ') : '';
          pDetails.append(make('p', `Cross-cohort selection: ${cross.selected_engine}/${cross.selected_family} ${cross.selected_id} · frontier [${frontier}]`, 'success'));
        }
      }
      view.append(pDetails);
    }
    const transferPaths = Array.isArray(report.transfer_paths) ? report.transfer_paths : [];
    for (const arm of report.arms) {
      const details = make('details');
      const trials = Array.isArray(arm.trials) ? arm.trials.filter(trial => typeof trial?.id === 'string') : [];
      const generated = trials.filter(trial => trial.status === 'generated').length;
      details.append(make('summary', `${arm.engine} / ${arm.family} (${arm.format})${report.plan_only ? '' : ` · ${generated}/${trials.length} generated`}`));
      const comparison = arm.atomic_comparison;
      const optimization = arm.optimization;
      if (optimization) {
        const best = optimization.comparison_to_stock;
        const gain = best?.status === 'improved' && Number.isFinite(best.reduction_percent)
          ? `${best.reduction_percent.toFixed(2)}% lower ${best.metric}` : '';
        details.append(make('p', [optimization.state, optimization.stopped_by, optimization.best_measured, gain]
          .filter(Boolean).join(' · ')));
        if (typeof optimization.resolution_stop?.reason === 'string'
            && optimization.resolution_stop.reason !== optimization.stopped_by) {
          details.append(make('p', `Resolution stop: ${optimization.resolution_stop.reason}`, 'hint'));
        }
      }
      const audited = arm.material_selection;
      if (audited?.audit) {
        const estimated = audited.comparison_to_stock;
        const change = estimated?.status === 'improved' && Number.isFinite(estimated.reduction_percent)
          ? `${estimated.reduction_percent.toFixed(2)}% lower error than stock` : estimated?.status;
        details.append(make('p', [audited.id, audited.audit.passes ? 'Material audit passed' : 'Material audit failed', change]
          .filter(Boolean).join(' · ')));
      } else if (audited?.state) details.append(make('p', audited.state));
      if (Number.isFinite(comparison?.screening_reduction_percent)) {
        details.append(make('p', `Matched atomic error reduction: ${comparison.screening_reduction_percent.toFixed(2)}% · ${comparison.selected}`));
      }
      if (report.joint_search && arm.search_space && typeof arm.search_space === 'object') {
        const attempted = Array.isArray(arm.attempted_controls) ? arm.attempted_controls.length : 0;
        const axes = Object.keys(arm.search_space).length;
        details.append(make('p', report.plan_only ? `${axes} available controls` : `${attempted}/${axes} controls attempted`));
      }
      const paths = transferPaths.filter(path => path?.to === `${arm.engine}/${arm.family}`
        && typeof path.from === 'string' && Array.isArray(path.controls));
      if (paths.length) {
        const routes = make('details');
        routes.append(make('summary', 'Eligible transfer paths'));
        for (const path of paths) routes.append(make('p', [path.from, path.controls.join(', ')].join(' · ')));
        details.append(routes);
      }
      const list = make('ul');
      for (const trial of trials) {
        const settings = Object.entries(trial.options || {}).map(([key, value]) => key + '=' + value).join(', ');
        const donor = trial.decision?.donor?.engine;
        const result = trial.decision?.recipient_result;
        const change = Number.isFinite(result?.reduction_percent) ? `${result.reduction_percent.toFixed(2)}% error reduction` : '';
        const material = trial.material_training;
        const ghost = trial.ghost_check?.status === 'detected'
          ? `Bound ghost detected ${(trial.ghost_check.states || []).join(', ')}`.trim()
          : trial.ghost_check?.status === 'positive_energy_detected'
            ? Number.isFinite(trial.ghost_check.basis_cutoff_Ry)
              ? `Positive-energy ghost detected at a ${trial.ghost_check.basis_cutoff_Ry} Ry basis cutoff`
              : 'Positive-energy ghost detected'
            : trial.ghost_check?.status === 'clear' ? 'Native bound-ghost check passed' : '';
        const refinements = material?.assessment?.convergence?.refinement_history?.length;
        const score = material?.resolved && Number.isFinite(material.error)
          ? `normalized material training error ${material.error.toPrecision(3)}` : '';
        list.append(make('li', [trial.id, trial.status, trial.baseline_only && 'comparison baseline', trial.binary_variant, donor && `from ${donor}`,
          (trial.decision?.kind === 'ghost_repair' || trial.decision?.purpose === 'ghost_repair') && 'Ghost recovery', ghost,
          result?.status, change, score, refinements && `QE refinements: ${refinements}`, material?.failure_stage, settings,
          trial.error || trial.material_training?.error_message || trial.cutoff_error || trial.output].filter(Boolean).join(' · ')));
      }
      if (list.childElementCount) details.append(list);
      view.append(details);
    }
    for (const item of Array.isArray(report.excluded) ? report.excluded : []) {
      if (typeof item?.reason === 'string') view.append(make('p', `${item.engine} / ${item.family} · ${item.reason}`, 'hint'));
    }
  };
  const renderReport = text => {
    const report = JSON.parse(text);
    if (report?.mode === 'native-screen') return renderNative(report);
    if (report?.mode === 'material-reference' && report.schema_version === 1) return renderReference(report);
    if (!report || report.schema_version !== 1 || !Array.isArray(report.results)
        || !report.results.every(row => row && typeof row.id === 'string')) {
      throw new Error('Choose a PseudoForge design report with candidate IDs.');
    }
    view.replaceChildren();
    const checkpoint = report.checkpoint;
    if (checkpoint?.version === 1) {
      const phases = {training: 'Training', heldout: 'Held-out evaluation', complete: 'Complete'};
      const phase = phases[checkpoint.phase] || 'Unknown phase';
      view.append(make('p', checkpoint.paused ? phase + ' paused. Resume from the local output directory.' : phase));
      if (typeof checkpoint.active?.id === 'string') view.append(make('p', 'Active candidate: ' + checkpoint.active.id));
    }
    view.append(make('p', 'Selected from training cases: ' + (report.selected || 'none')));
    if (typeof report.selection_objective === 'string') {
      view.append(make('p', 'Selection objective: ' + report.selection_objective, 'hint'));
    }
    if (typeof report.pareto_domain?.note === 'string') {
      view.append(make('p', report.pareto_domain.note, 'hint'));
    }
    if (Array.isArray(report.portfolio?.excluded)) {
      const details = make('details');
      details.append(make('summary', 'Engine discovery'));
      const included = report.portfolio.included;
      if (Array.isArray(included)) {
        details.append(make('p', 'Included: ' + included.filter(item => item && typeof item.engine === 'string')
          .map(item => item.engine + ' / ' + item.family + ' (' + item.profile + ')').join(', ')));
      }
      const excluded = make('ul');
      for (const item of report.portfolio.excluded) {
        if (item && typeof item.reason === 'string') excluded.append(make('li', item.engine + ' / ' + item.family + ' · ' + item.reason));
      }
      if (excluded.childElementCount) details.append(excluded);
      else details.append(make('p', 'All requested engine and formulation pairs were included.'));
      view.append(details);
    }
    if (report.search && typeof report.search.strategy === 'string') {
      const details = make('details');
      details.append(make('summary', 'Search allocation and budget'));
      const search = report.search;
      details.append(make('p', 'Strategy: ' + search.strategy));
      if (Number.isFinite(search.training_wall_seconds)) details.append(make('p', 'Training budget: ' + search.training_wall_seconds + ' s'));
      if (Number.isFinite(search.training_core_hours)) details.append(make('p', 'Local training budget: ' + search.training_core_hours + ' core-hours'));
      const usage = report.resource_accounting;
      const cpu = usage?.training_trial_cpu_seconds;
      if (Number.isFinite(cpu)) details.append(make('p', 'Measured training CPU time: ' + cpu.toFixed(2) + ' s'));
      const charged = usage?.training_elapsed_core_hours;
      if (Number.isFinite(charged)) details.append(make('p', 'Charged elapsed core-hours: ' + charged.toPrecision(4)));
      if (typeof search.stop_reason === 'string') details.append(make('p', search.stop_reason));
      const order = make('ol');
      const transfers = new Map((Array.isArray(search.decisions) ? search.decisions : [])
        .filter(decision => typeof decision?.transfer?.donor_id === 'string')
        .map(decision => [decision.id, decision.transfer]));
      for (const id of Array.isArray(search.trial_order) ? search.trial_order : []) {
        if (typeof id !== 'string') continue;
        const transfer = transfers.get(id);
        const controls = transfer?.applied_controls || (transfer?.applied_scale ? {rcut_scale: transfer.applied_scale} : {});
        const settings = Object.entries(controls).map(([key, value]) => key + '=' + value).join(', ');
        order.append(make('li', transfer ? [id + ' ← ' + transfer.donor_id, settings].filter(Boolean).join(' · ') : id));
      }
      if (order.childElementCount) details.append(order);
      view.append(details);
    }
    const verified = report.meets_reference_constraints === true;
    const qualification = report.qualification;
    const outcome = qualification && Array.isArray(qualification.results) && Array.isArray(qualification.shortlist)
      ? `Qualification: ${qualification.results.filter(item => item?.qualified === true).length}/${qualification.shortlist.length} finalists passed.`
      : verified ? 'Held-out reference constraints passed.'
      : report.test?.error ? 'Held-out calculation stopped: ' + report.test.error
      : report.test ? 'Held-out reference constraints failed.'
      : report.selected ? 'Held-out verification is pending.'
      : report.plan_only ? 'The plan contains no measured candidates.'
      : 'No candidate has qualified in training.';
    view.append(make('p', outcome, verified ? 'success' : report.test ? 'error' : 'hint'));
    const baseline = report.baseline;
    if (typeof baseline?.id === 'string' && baseline.id !== report.selected) {
      const result = baseline.test;
      const status = baseline.qualified === true ? 'qualified on the same held-out cases'
        : result?.error ? 'calculation stopped'
        : result ? 'did not qualify' : 'evaluation pending';
      view.append(make('p', `Declared baseline ${baseline.id} · ${status}.`,
        baseline.qualified === true ? 'success' : 'hint'));
    }
    const recommendation = report.recommended;
    if (typeof recommendation?.id === 'string') {
      const audit = recommendation.scope === 'independent_audit';
      view.append(make('p', `Recommended potential ${recommendation.id} · ${audit
        ? 'passed the independent audit' : 'qualified on the supplied cases'}.`, 'success'));
      const candidate = recommendation.candidate;
      if (typeof candidate?.engine === 'string') {
        view.append(make('p', [candidate.engine, candidate.family, candidate.profile].filter(Boolean).join(' / ')));
      }
      if (recommendation.pseudo_sha256 && typeof recommendation.project === 'string') {
        for (const filename of Object.keys(recommendation.pseudo_sha256)) {
          view.append(make('p', recommendation.project + '/pseudos/' + filename, 'hint'));
        }
      }
    } else if (report.qualification?.audit?.qualified === false) {
      view.append(make('p', 'The locked recommendation failed the independent audit.', 'error'));
    }
    view.append(make('p', report.verification_scope || 'Results apply only to the supplied structures, references and tolerances.', 'hint'));
    if (Array.isArray(report.reference_kinds) && report.reference_kinds.includes('synthetic-test')) view.append(make('p', 'Synthetic test data: these results are not a physical verification.', 'error'));
    const table = make('table');
    const head = make('thead'); const header = make('tr');
    const hasConvergence = report.results.some(result => result.training?.convergence);
    const headings = ['Candidate', 'Status', 'Base SCF time (s)', 'Worst error / tolerance', 'Training frontier'];
    if (hasConvergence) headings.push('Numerical stability');
    for (const text of headings) header.append(make('th', text));
    head.append(header); table.append(head);
    const body = make('tbody');
    for (const result of report.results) {
      const row = make('tr');
      const training = result.training || {};
      const cost = Number.isFinite(training.cost_seconds) ? training.cost_seconds.toFixed(3) : '—';
      const error = Number.isFinite(training.worst_normalized_error) ? training.worst_normalized_error.toFixed(3) : '—';
      const levels = Array.isArray(training.convergence?.levels) ? training.convergence.levels : [];
      const failure = levels.find(level => typeof level?.error === 'string');
      const status = result.error || failure?.error || (training.passes === true
        ? 'Feasible' : training.passes === false ? 'Rejected' : result.status);
      const values = [result.id, status, cost, error, Array.isArray(report.pareto) && report.pareto.includes(result.id) ? 'yes' : ''];
      if (hasConvergence) {
        const ratios = levels.flatMap(level =>
          [level?.from_base?.worst_normalized_drift, level?.from_previous?.worst_normalized_drift]
        ).filter(Number.isFinite);
        const stability = training.convergence ? (training.convergence.passes ? 'Passed' : 'Failed') : 'Not measured';
        values.push(ratios.length ? stability + ' · drift/limit ' + Math.max(...ratios).toFixed(3) : stability);
      }
      for (const text of values) row.append(make('td', String(text || '—')));
      body.append(row);
    }
    table.append(body); const scroll = make('div', '', 'table-scroll'); scroll.append(table); view.append(scroll);
    if (!report.results.length) view.append(make('p', 'This is a plan; no candidates have been measured.', 'hint'));
    if (report.test) {
      if (report.test.convergence) view.append(make('p', report.test.convergence.passes ? 'Held-out numerical stability passed.' : 'Held-out numerical stability failed.'));
      const details = make('details');
      details.append(make('summary', 'Held-out measurements'), make('pre', JSON.stringify(report.test, null, 2)));
      view.append(details);
    }
  };
  reportFile.addEventListener('change', () => read(reportFile, renderReport,
    message => view.replaceChildren(make('p', message, 'error')), 32));
  results.append(reportLabel, view); host.append(intro, guide, make('p'), custom, automatic, editor, results); validate();
});
