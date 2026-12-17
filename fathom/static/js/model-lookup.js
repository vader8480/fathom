// Look up a new model with the language model (FR-LIB-11, SPEC §6.13.13): a wizard over openWizard.
//
// 1 Model — manufacturer, model and an optional note, under the destination line (provider, model, host;
//   only these strings are sent). Without a configured language model the step says so and stops.
// 2 Look up — one request per press (POST /api/v2/library/lookup). When the library already has a close
//   match the server answers 409 without asking; the user can use that model or ask anyway.
// 3 Check — every field is editable under the "AI-suggested, verify" banner: names, id, kind, category and
//   its typed specs, rack units and dimensions, port groups (cards, phone first), part number, link, notes.
// Review + Save — POST /api/v2/library/lookup/save; resolves with the saved template (null when cancelled).
import { h } from './dom.js';
import { openWizard } from './wizard.js';
import {
  AI_LABEL, PORT_DIRS, askErrors, askKey, blankPort, confidenceText, destinationText, formErrors, formFromDraft, lookupBody, portsSummary,
  templateFromForm, unavailableText,
} from './model-lookup-core.js';

const DIR_LABELS = { in: 'In', out: 'Out', io: 'In / out' };

function vocabOf(ctx) { return ctx.vocab || (ctx.store && ctx.store.vocab) || {}; }
function kindsOf(ctx) { const k = Object.keys(vocabOf(ctx).kinds || {}); return k.length ? k.sort() : ['other']; }
function mediaOf(ctx) { const m = Object.keys(vocabOf(ctx).media || {}); return m.length ? m.sort() : ['analog', 'network', 'other']; }
function label(map, k) { const m = (map || {})[k]; return (m && m.label) || String(k).replace(/_/g, ' '); }

function fld(text, control, cls, hint) {
  const kids = [h('span', { class: 'wz-label' }, text), control];
  if (hint) kids.push(h('span', { class: 'wz-hint' }, hint));
  return h('label', { class: 'wz-field ml-field' + (cls ? ' ' + cls : '') }, kids);
}

function aiBanner(d) {
  const ai = d.form ? d.form.ai_suggested || {} : {};
  const who = ai.model ? (d.res && d.res.destination ? d.res.destination.label + ' ' : '') + ai.model : 'a language model';
  return h('div', { class: 'ml-ai', role: 'note', 'data-confidence': d.res ? d.res.confidence || '' : '' }, [
    h('strong', { class: 'ml-ai-title' }, AI_LABEL),
    h('p', null, 'Written by ' + who + '. Check every value against the manufacturer\u2019s datasheet before you rely on it; the saved model stays marked as AI-suggested.'),
    d.res ? h('span', { class: 'ml-chip' }, confidenceText(d.res.confidence, d.res.recognised)) : null,
  ]);
}

// opts: {manufacturer, model, query, status}. Resolves with the saved (or chosen existing) template, else null.
export function openModelLookup(ctx, opts) {
  opts = opts || {};
  if (ctx.ensureCss) ctx.ensureCss('model-lookup.css');
  const statusP = opts.status ? Promise.resolve(opts.status) : (ctx.api && ctx.api.modelLookupStatus
    ? ctx.api.modelLookupStatus().then(null, function (e) { return { available: false, reason: 'error', message: 'Could not check the language model: ' + (e.message || e) }; })
    : Promise.resolve({ available: false, reason: 'offline', message: 'Looking up models needs the server.' }));
  return statusP.then(function (status) { return run(ctx, opts, status || {}); });
}

function run(ctx, opts, status) {
  const vocab = vocabOf(ctx);
  const dest = status.destination || null;
  const categories = (status.categories || []).slice();
  const data = { manufacturer: opts.manufacturer || '', model: opts.model || opts.query || '', note: '', asking: false, askError: null, exists: null,
    res: null, form: null, sentKey: '', force: false, saved: null };
  let gen = 0;

  function destName() { return dest ? (dest.label || dest.provider) + (dest.host ? ' (' + dest.host + ')' : '') : 'the language model'; }
  function catFields(id) { const c = categories.filter(function (x) { return x.id === id; })[0]; return c ? c.fields || [] : []; }

  // ------------------------------------------------------------ step 1: model

  const ask = {
    key: 'ask',
    label: 'Model',
    render: function (body, d) {
      if (!status.available) {
        body.appendChild(h('div', { class: 'ml-unavailable', role: 'alert', 'data-reason': status.reason || '', 'data-field': 'available' }, [
          h('strong', null, status.reason === 'not_configured' ? 'Look-up needs a language model' : 'Look-up is not available'),
          h('p', null, unavailableText(status)),
        ]));
        return;
      }
      body.appendChild(h('div', { class: 'ml-dest', role: 'note', 'data-local': dest && dest.local ? 'true' : 'false', 'data-provider': dest ? dest.provider : '' }, [
        h('strong', { class: 'ml-dest-title' }, dest && dest.local ? 'Stays on your network' : 'Leaves your network'),
        h('p', { class: 'ml-dest-text' }, destinationText(dest)),
        h('p', { class: 'muted ml-dest-keep' }, 'Nothing is asked until you press Next, and nothing is saved until you check the answer.'),
      ]));
      const input = function (key, attrs) {
        const el = h(attrs && attrs.rows ? 'textarea' : 'input', Object.assign({ id: 'ml-' + key, name: key, autocomplete: 'off' }, attrs || {}));
        el.value = d[key];
        el.addEventListener('input', function () { d[key] = el.value; });
        return el;
      };
      body.appendChild(h('div', { class: 'ml-grid' }, [
        fld('Manufacturer', input('manufacturer', { maxlength: '120', placeholder: 'e.g. Allen & Heath', autofocus: !d.manufacturer })),
        fld('Model', input('model', { maxlength: '120', placeholder: 'e.g. dLive S7000', autofocus: !!d.manufacturer })),
        fld('Note for the language model (optional)', input('note', { rows: '2', maxlength: '500', placeholder: 'e.g. the S7000 surface, not the MixRack' }), 'ml-wide'),
      ]));
    },
    validate: function (d) { return status.available ? askErrors(d) : { available: 'Look-up is not available' }; },
  };

  // ------------------------------------------------------------ step 2: look up

  function needsSend(d) { return !d.res || d.sentKey !== askKey(d); }

  function send(w, o) {
    o = o || {};
    const my = ++gen;
    const key = askKey(data);
    if (!o.force && data.sentKey !== key) data.force = false;
    data.asking = true;
    data.askError = null;
    data.exists = null;
    data.res = null;
    ctx.api.modelLookup(lookupBody(data, { force: o.force || data.force, plainText: o.plainText })).then(function (res) {
      if (my !== gen) return;
      data.asking = false;
      data.sentKey = key;
      data.res = res || {};
      data.form = formFromDraft(data.res);
      w.markDirty();
      w.rerender();
    }, function (e) {
      if (my !== gen) return;
      data.asking = false;
      if (e && e.code === 'exists_in_library') data.exists = (e.details && e.details.matches) || [];
      else data.askError = e || new Error('The language model did not answer');
      data.sentKey = key;
      w.rerender();
    });
  }

  function useExisting(w, id) {
    const p = ctx.api.template ? ctx.api.template(id, ctx.project) : Promise.resolve(null);
    p.then(function (t) { w.finish(t); }, function (e) { if (ctx.toast) ctx.toast(e.message || String(e), 'err'); });
  }

  const look = {
    key: 'look',
    label: 'Look up',
    render: function (body, d, w) {
      if (!d.asking && needsSend(d) && (d.sentKey !== askKey(d) || (!d.askError && !d.exists))) send(w);
      if (d.asking) {
        body.appendChild(h('div', { class: 'ml-asking', role: 'status', 'data-field': 'look' }, [
          h('span', { class: 'ml-spin', 'aria-hidden': 'true' }), ' Asking ' + destName() + ' about ' + d.manufacturer.trim() + ' ' + d.model.trim() + '\u2026',
        ]));
        return;
      }
      if (d.exists) {
        body.appendChild(h('div', { class: 'ml-exists', role: 'status', 'data-field': 'look' }, [
          h('p', null, [h('strong', null, 'The library already has a close match.'), ' Nothing was sent.']),
          h('ul', { class: 'ml-matches' }, d.exists.map(function (m) {
            return h('li', null, [
              h('span', null, [m.manufacturer, m.model].filter(Boolean).join(' ') || m.template),
              h('button', { type: 'button', class: 'small ml-use', 'data-template': m.template, onclick: function () { useExisting(w, m.template); } }, 'Use this model'),
            ]);
          })),
          h('button', { type: 'button', id: 'ml-ask-anyway', onclick: function () { d.force = true; send(w, { force: true }); w.rerender(); } }, 'Ask ' + destName() + ' anyway'),
        ]));
        return;
      }
      if (d.askError) {
        const e = d.askError;
        const plain = e.code === 'tools_unsupported';
        body.appendChild(h('div', { class: 'ml-error', role: 'alert', 'data-code': e.code || '' }, [
          h('p', null, (e.code === 'not_configured' ? '' : 'The look-up failed: ') + (e.message || 'unknown error')),
          e.code === 'cap' || e.code === 'not_configured' || e.code === 'forbidden' ? null
            : h('button', { type: 'button', id: 'ml-retry', 'data-field': 'look', onclick: function () { send(w, { plainText: plain }); w.rerender(); } },
              plain ? 'Ask again as plain text' : 'Ask again'),
          h('p', { class: 'muted ml-retry-note' }, 'Asking again makes one more request, counted against this server\u2019s daily limit.'),
        ]));
        return;
      }
      const res = d.res || {};
      body.appendChild(h('p', { class: 'ml-ok', role: 'status', 'data-field': 'look' }, res.recognised === false
        ? 'The language model did not recognise this model. You can still fill in the details by hand on the next step.'
        : 'Got an answer: ' + portsSummary(d.form.ports) + '. Check it on the next step; nothing is saved yet.'));
    },
    validate: function (d) {
      if (d.asking || needsSend(d)) return { look: d.exists ? 'Use the existing model or ask anyway' : d.askError ? 'The look-up failed' : 'Waiting for the answer\u2026' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 3: check

  const check = {
    key: 'check',
    label: 'Check',
    render: function (body, d, w) {
      const f = d.form;
      body.appendChild(aiBanner(d));
      const warnings = (d.res.warnings || []).concat(d.res.problems || []);
      if (warnings.length) {
        body.appendChild(h('ul', { class: 'ml-warnings', 'aria-label': 'Fixed or dropped while reading the answer' }, warnings.map(function (x) { return h('li', null, x); })));
      }
      const input = function (key, attrs, target) {
        const obj = target || f;
        const el = h(attrs && attrs.rows ? 'textarea' : 'input', Object.assign({ id: 'ml-f-' + key, name: key, autocomplete: 'off' }, attrs || {}));
        el.value = obj[key] === undefined || obj[key] === null ? '' : String(obj[key]);
        el.addEventListener('input', function () { obj[key] = el.value; });
        return el;
      };
      const select = function (key, options, onChange) {
        const el = h('select', { id: 'ml-f-' + key, name: key }, options.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
        el.value = f[key] || '';
        el.addEventListener('change', function () { f[key] = el.value; if (onChange) onChange(); });
        return el;
      };
      const specHost = h('div', { class: 'ml-grid', id: 'ml-specs' });
      function renderSpecs() {
        specHost.innerHTML = '';
        Object.keys(f.specs).forEach(function (k) { if (!catFields(f.category).some(function (sf) { return sf.key === k; })) delete f.specs[k]; });
        catFields(f.category).forEach(function (sf) {
          const id = 'ml-spec-' + sf.key;
          const cur = f.specs[sf.key];
          let el;
          if (sf.type === 'select' || sf.type === 'bool') {
            const opts2 = sf.type === 'bool' ? [['', '\u2014'], ['true', 'Yes'], ['false', 'No']]
              : [['', '\u2014']].concat((sf.options || []).map(function (o) { return [o, o.replace(/_/g, ' ')]; }));
            el = h('select', { id: id, name: 'spec-' + sf.key }, opts2.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
            el.value = cur === undefined || cur === null ? '' : String(cur);
            el.addEventListener('change', function () { f.specs[sf.key] = sf.type === 'bool' ? (el.value === '' ? null : el.value === 'true') : el.value; });
          } else {
            const t = sf.type === 'date' ? { type: 'date' } : (sf.type === 'int' || sf.type === 'number')
              ? { type: 'number', min: '0', step: sf.type === 'int' ? '1' : 'any', inputmode: sf.type === 'int' ? 'numeric' : 'decimal' } : { maxlength: '200' };
            el = h('input', Object.assign({ id: id, name: 'spec-' + sf.key, autocomplete: 'off' }, t));
            el.value = cur === undefined || cur === null ? '' : String(cur);
            el.addEventListener('input', function () {
              f.specs[sf.key] = (sf.type === 'int' || sf.type === 'number') && el.value !== '' ? Number(el.value) : el.value;
            });
          }
          specHost.appendChild(fld(sf.label + (sf.unit ? ' (' + sf.unit + ')' : ''), el));
        });
        specSection.hidden = !specHost.childNodes.length;
      }
      const specSection = h('fieldset', { class: 'ml-section' }, [h('legend', null, 'Type details'), specHost]);
      body.appendChild(h('fieldset', { class: 'ml-section' }, [h('legend', null, 'Model'), h('div', { class: 'ml-grid' }, [
        fld('Manufacturer', input('manufacturer', { maxlength: '120' })),
        fld('Model', input('model', { maxlength: '120' })),
        fld('Display name', input('name', { maxlength: '120' })),
        fld('Kind', select('kind', kindsOf(ctx).map(function (k) { return [k, label(vocab.kinds, k)]; }))),
        fld('Category', select('category', [['', 'From kind']].concat(categories.map(function (c) { return [c.id, c.label]; })), function () { renderSpecs(); w.revalidate(); })),
        fld('Library id', input('id', { maxlength: '80', autocapitalize: 'off', spellcheck: 'false' }), '', 'Used in links and imports; must be unique.'),
      ])]));
      body.appendChild(specSection);
      renderSpecs();
      const dante = h('input', { type: 'checkbox', id: 'ml-f-dante', name: 'dante' });
      dante.checked = !!f.dante;
      dante.addEventListener('change', function () { f.dante = dante.checked; });
      body.appendChild(h('fieldset', { class: 'ml-section' }, [h('legend', null, 'Size and power'), h('div', { class: 'ml-grid ml-grid-3' }, [
        fld('Rack units', input('ru', { type: 'number', min: '1', max: '60', step: '1', inputmode: 'numeric', placeholder: 'not racked' })),
        fld('Rack width', select('width', [['', '\u2014'], ['full', 'Full'], ['half', 'Half']])),
        fld('Depth (mm)', input('depth_mm', { type: 'number', min: '0', step: 'any', inputmode: 'decimal' })),
        fld('Weight (kg)', input('weight_kg', { type: 'number', min: '0', step: 'any', inputmode: 'decimal' })),
        fld('Max power (W)', input('power_w', { type: 'number', min: '0', step: 'any', inputmode: 'decimal' })),
        fld('DMX footprint (ch)', input('dmx_footprint', { type: 'number', min: '1', max: '512', step: '1', inputmode: 'numeric' })),
        h('div', { class: 'wz-field wz-check ml-field' }, h('label', { for: 'ml-f-dante' }, [dante, ' Dante device'])),
      ])]));
      const portList = h('div', { class: 'ml-ports', id: 'ml-ports' });
      const portSum = h('p', { class: 'muted ml-port-sum', 'aria-live': 'polite' });
      function drawPorts() {
        portList.innerHTML = '';
        f.ports.forEach(function (p, i) { portList.appendChild(portCard(p, i)); });
        portSum.textContent = portsSummary(f.ports);
      }
      function portCard(p, i) {
        const pre = 'port-' + i + '-';
        const pin = function (key, attrs) {
          const el = h('input', Object.assign({ name: pre + key, autocomplete: 'off', 'aria-label': key + ' of port group ' + (i + 1) }, attrs || {}));
          el.value = p[key];
          el.addEventListener('input', function () { p[key] = el.value; portSum.textContent = portsSummary(f.ports); });
          return el;
        };
        const psel = function (key, options) {
          const el = h('select', { name: pre + key }, options.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
          el.value = p[key];
          el.addEventListener('change', function () { p[key] = el.value; });
          return el;
        };
        return h('fieldset', { class: 'ml-port', 'data-index': String(i) }, [
          h('legend', null, [h('span', null, 'Port group ' + (i + 1)),
            h('button', { type: 'button', class: 'small ghost ml-port-del', 'aria-label': 'Remove port group ' + (p.group || i + 1), onclick: function () {
              f.ports.splice(i, 1); drawPorts(); w.markDirty(); w.revalidate();
            } }, '\u00d7')]),
          h('div', { class: 'ml-grid ml-grid-3' }, [
            fld('Name', pin('group', { maxlength: '60' }), 'ml-wide'),
            fld('Direction', psel('dir', PORT_DIRS.map(function (x) { return [x, DIR_LABELS[x]]; }))),
            fld('Signal', psel('medium', mediaOf(ctx).map(function (m) { return [m, label(vocab.media, m)]; }))),
            fld('Connector', pin('connector', { maxlength: '40' })),
            fld('Count', pin('count', { type: 'number', min: '1', max: '512', step: '1', inputmode: 'numeric' })),
            fld('Channels each', pin('channels', { type: 'number', min: '1', step: '1', inputmode: 'numeric', placeholder: '1' })),
          ]),
        ]);
      }
      drawPorts();
      body.appendChild(h('fieldset', { class: 'ml-section', 'data-field': 'ports' }, [h('legend', null, 'Inputs and outputs'), portSum, portList,
        h('button', { type: 'button', id: 'ml-add-port', class: 'small', onclick: function () {
          f.ports.push(blankPort()); drawPorts(); w.markDirty(); w.revalidate();
          const names = portList.querySelectorAll('input[name$="-group"]');
          if (names.length) names[names.length - 1].focus();
        } }, 'Add a port group')]));
      body.appendChild(h('fieldset', { class: 'ml-section' }, [h('legend', null, 'Reference'), h('div', { class: 'ml-grid' }, [
        fld('Part number', input('part_number', { maxlength: '80' })),
        fld('Datasheet link', input('source_url', { type: 'url', maxlength: '500', inputmode: 'url', autocapitalize: 'off', spellcheck: 'false' }), '',
          'Suggested by the language model; open it yourself to check. Fathom never fetches it.'),
        fld('Notes', input('notes', { rows: '3', maxlength: '1000' }), 'ml-wide'),
      ])]));
    },
    validate: function (d) {
      return formErrors(d.form, { kinds: kindsOf(ctx), media: mediaOf(ctx), categories: categories.map(function (c) { return c.id; }) });
    },
  };

  return openWizard(ctx, {
    key: 'model-lookup',
    title: 'Look up a new model',
    data: data,
    steps: [ask, look, check],
    reviewLabel: 'Review',
    discardText: 'Discard this look-up and everything you changed?',
    submitLabel: 'Save to library',
    busyLabel: 'Saving\u2026',
    review: function (d) {
      const t = templateFromForm(d.form);
      const catLabel = (categories.filter(function (c) { return c.id === t.category; })[0] || {}).label || 'from kind';
      return h('div', { class: 'ml-review' }, [
        aiBanner(d),
        h('p', null, [h('strong', null, t.name || (t.manufacturer + ' ' + t.model)), ' (' + t.id + ') is saved to the library for everyone on this server.']),
        h('ul', { class: 'ml-review-list' }, [
          h('li', null, 'Kind: ' + label(vocab.kinds, t.kind) + ' \u00b7 category: ' + catLabel),
          h('li', null, 'Ports: ' + portsSummary(d.form.ports)),
          h('li', null, [t.ru ? t.ru + ' U' + (t.width === 'half' ? ' (half width)' : '') : 'Not rack-mounted', t.depth_mm ? ' \u00b7 ' + t.depth_mm + ' mm deep' : '',
            t.weight_kg ? ' \u00b7 ' + t.weight_kg + ' kg' : '', t.power_w ? ' \u00b7 ' + t.power_w + ' W' : ''].join('')),
        ]),
      ]);
    },
    submit: function (d) {
      return ctx.api.modelLookupSave(templateFromForm(d.form)).then(function (t) {
        d.saved = t;
        if (ctx.toast) ctx.toast('Saved ' + ((t && (t.name || t.model)) || 'the model') + ' to the library (AI-suggested)', 'ok');
        return t;
      }, function (e) {
        if (e && e.code === 'exists' && e.details && e.details.suggested_id) {
          d.form.id = e.details.suggested_id;
          throw new Error('That library id is taken, so it was changed to ' + e.details.suggested_id + '. Save again to use it.');
        }
        if (e && e.code === 'invalid' && e.details && e.details.problems) throw new Error((e.message || 'Not valid') + ': ' + e.details.problems.join('; '));
        throw e;
      });
    },
    result: function (t) {
      return { text: 'Saved ' + ((t && (t.name || t.model)) || 'the model') + ' to the library, marked ' + AI_LABEL + '.' };
    },
    onClose: function () { gen += 1; },
  });
}
