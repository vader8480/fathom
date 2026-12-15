// Inventory › Import from photos (FR-INV-14..16, SPEC §6.7.4): a wizard over openWizard.
//
// 1 Photos — the destination (provider, model, host; local or internet) is shown before any file is
//   chosen; photos are re-encoded in the browser (long edge ≤ 2000 px, JPEG), which also drops EXIF
//   such as GPS; an explicit consent box naming the destination gates Next.
// 2 Read — one request per consent (POST …/inventory/photo-import); the tick is used up by the send, so a
//   changed photo set, note or room needs a fresh tick, and every re-send is a button naming the destination.
// 3 Check items — every proposal is editable (name, make, model, kind, quantity, serials, asset tags,
//   cost, …) with a live "what Apply creates" line; rows can be dropped or added.
// Review + Apply — POST …/photo-import/apply: one revision; Undo in the toast.
// Photos live only in this dialog's memory and are dropped when it closes; nothing is stored.
import { h } from './dom.js';
import { openWizard } from './wizard.js';
import { invertOps } from './model-core.js';
import {
  MAX_IMAGES, planText, planTotals, destinationText, consentLabel, consentFor, itemErrors, cleanItems, fitSize,
} from './photo-import-core.js';

const STATUS_OPTIONS = [['', 'Installed'], ['spare', 'Spare'], ['planned', 'Planned']];
const ACCEPT = 'image/jpeg,image/png,image/webp,image/gif';

function kindsOf(ctx) {
  const v = ctx.vocab || (ctx.store && ctx.store.vocab) || {};
  const k = Object.keys(v.kinds || {});
  return k.length ? k.sort() : ['other'];
}

function roomsOf(ctx) {
  return ((ctx.store && ctx.store.doc && ctx.store.doc.rooms) || []).filter(function (r) { return r && r.id; });
}

function roomLabel(ctx, id) {
  if (!id) return 'Shared inventory';
  const r = roomsOf(ctx).filter(function (x) { return x.id === id; })[0];
  return r ? (r.name || r.id) : id;
}

// File -> {name, dataUrl, bytes}: decoded by the browser, scaled, re-encoded as JPEG (no metadata).
function readPhoto(file) {
  return new Promise(function (resolve, reject) {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = function () {
      try {
        const size = fitSize(img.naturalWidth, img.naturalHeight);
        const canvas = document.createElement('canvas');
        canvas.width = size.w;
        canvas.height = size.h;
        const g = canvas.getContext('2d');
        g.fillStyle = '#fff';
        g.fillRect(0, 0, size.w, size.h);
        g.drawImage(img, 0, 0, size.w, size.h);
        const dataUrl = canvas.toDataURL('image/jpeg', 0.85);
        URL.revokeObjectURL(url);
        resolve({ name: file.name || 'photo', dataUrl: dataUrl, bytes: Math.round((dataUrl.length - dataUrl.indexOf(',') - 1) * 3 / 4) });
      } catch (e) {
        URL.revokeObjectURL(url);
        reject(e);
      }
    };
    img.onerror = function () {
      URL.revokeObjectURL(url);
      reject(new Error(file.name + ' could not be read. Use a JPEG, PNG, WebP or GIF photo.'));
    };
    img.src = url;
  });
}

function fld(label, control, cls) {
  return h('label', { class: 'wz-field pi-field' + (cls ? ' ' + cls : '') }, [h('span', { class: 'wz-label' }, label), control]);
}

function blankItem() {
  return { keep: true, name: '', manufacturer: '', model: '', kind: 'other', quantity: 1, serials: '', asset_tags: '', vendor: '', unit_cost: '',
    currency: '', purchase_date: '', po: '', notes: '', condition: '', confidence: 'high', source: 'other', added: true };
}

function editable(item) {
  return Object.assign({}, item, {
    keep: true,
    serials: (item.serials || []).join('\n'),
    asset_tags: (item.asset_tags || []).join('\n'),
    unit_cost: item.unit_cost === null || item.unit_cost === undefined ? '' : String(item.unit_cost),
  });
}

export function openPhotoImport(ctx, opts) {
  opts = opts || {};
  if (ctx.ensureCss) ctx.ensureCss('photo-import.css');
  const store = ctx.store;
  const status = opts.status || {};
  const dest = status.destination || null;
  const startRoom = store && store.room && store.room !== '*' ? store.room : '';
  const data = { photos: [], hint: '', room: startRoom, consent: false, sentKey: '', reading: false, readError: null, items: null, document: null,
    note: '', status: '', applied: null };
  let gen = 0;

  function photosKey() {
    return data.photos.map(function (p) { return p.name + ':' + p.bytes; }).join('|') + '\u0000' + data.hint + '\u0000' + data.room;
  }

  // ------------------------------------------------------------ step 1: photos

  const photos = {
    key: 'photos',
    label: 'Photos',
    render: function (body, d, w) {
      body.appendChild(h('div', { class: 'pi-dest', role: 'note', 'data-local': dest && dest.local ? 'true' : 'false', 'data-provider': dest ? dest.provider : '' }, [
        h('strong', { class: 'pi-dest-title' }, dest && dest.local ? 'Stays on your network' : 'Leaves your network'),
        h('p', { class: 'pi-dest-text' }, destinationText(dest)),
        h('p', { class: 'pi-dest-keep muted' }, 'Fathom does not keep the photos: they are sent once to read the items and then discarded. Nothing is saved until you review the items.'),
      ]));
      const file = h('input', { id: 'pi-files', type: 'file', name: 'photos', accept: ACCEPT, multiple: true });
      const thumbs = h('ul', { class: 'pi-thumbs', 'aria-label': 'Chosen photos' });
      const msg = h('p', { class: 'pi-file-msg', 'aria-live': 'polite' });
      const consent = h('input', { id: 'pi-consent', type: 'checkbox', name: 'consent' });
      consent.checked = d.consent;
      const consentText = h('span', null, consentLabel(dest, d.photos.length));
      function drawThumbs() {
        thumbs.innerHTML = '';
        d.photos.forEach(function (p, i) {
          thumbs.appendChild(h('li', { class: 'pi-thumb' }, [
            h('img', { src: p.dataUrl, alt: p.name }),
            h('span', { class: 'pi-thumb-name' }, p.name),
            h('button', { type: 'button', class: 'small ghost pi-thumb-remove', 'aria-label': 'Remove ' + p.name, onclick: function () {
              d.photos.splice(i, 1);
              d.consent = false;
              consent.checked = false;
              drawThumbs();
              w.markDirty();
              w.revalidate();
            } }, '\u00d7'),
          ]));
        });
        consentText.textContent = consentLabel(dest, d.photos.length);
        file.disabled = d.photos.length >= MAX_IMAGES;
      }
      file.addEventListener('change', function () {
        const files = Array.prototype.slice.call(file.files || [], 0, Math.max(0, MAX_IMAGES - d.photos.length));
        const skipped = (file.files ? file.files.length : 0) - files.length;
        file.value = '';
        if (!files.length) { if (skipped) msg.textContent = 'At most ' + MAX_IMAGES + ' photos at a time.'; return; }
        msg.textContent = 'Preparing ' + files.length + (files.length === 1 ? ' photo' : ' photos') + '\u2026';
        d.preparing = true;
        w.revalidate();
        Promise.all(files.map(function (f) { return readPhoto(f).then(null, function (e) { return { error: e.message || String(e) }; }); })).then(function (res) {
          d.preparing = false;
          const bad = res.filter(function (r) { return r.error; });
          res.filter(function (r) { return !r.error; }).forEach(function (r) { d.photos.push(r); });
          d.consent = false;
          consent.checked = false;
          msg.textContent = bad.map(function (b) { return b.error; }).join(' ') + (skipped ? ' At most ' + MAX_IMAGES + ' photos at a time.' : '');
          drawThumbs();
          w.markDirty();
          w.revalidate();
        });
      });
      consent.addEventListener('change', function () { d.consent = consent.checked; w.revalidate(); });
      const hint = h('textarea', { id: 'pi-hint', name: 'hint', rows: '2', maxlength: '2000', placeholder: 'Optional: e.g. “Invoice from Full Compass, the four SM58s are for the youth room”' });
      hint.value = d.hint;
      hint.addEventListener('input', function () { d.hint = hint.value; w.revalidate(); });
      const room = h('select', { id: 'pi-room', name: 'room' });
      roomsOf(ctx).forEach(function (r) { room.appendChild(h('option', { value: r.id }, r.name || r.id)); });
      room.appendChild(h('option', { value: '' }, 'Shared inventory (no room)'));
      room.value = d.room;
      room.addEventListener('change', function () { d.room = room.value; w.revalidate(); });
      body.appendChild(fld('Receipts, packing slips, nameplates or serial stickers (up to ' + MAX_IMAGES + ')', file, 'pi-files'));
      body.appendChild(thumbs);
      body.appendChild(msg);
      body.appendChild(fld('Note for the model', hint));
      body.appendChild(fld('Add to', room));
      body.appendChild(h('div', { class: 'pi-consent' }, h('label', { for: 'pi-consent' }, [consent, ' ', consentText])));
      drawThumbs();
    },
    validate: function (d) {
      if (d.preparing) return { photos: 'Preparing the photos\u2026' };
      if (!d.photos.length) return { photos: 'Choose at least one photo' };
      if (!d.consent && needsSend(d)) return { consent: 'Confirm where the photos are sent' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 2: read

  function needsSend(d) { return d.items === null || d.sentKey !== photosKey(); }
  function destName() { return dest ? (dest.label || dest.provider) + (dest.host ? ' (' + dest.host + ')' : '') : 'the provider'; }

  // `plainText`: the user asked to send again without tool calls after a tools_unsupported reply.
  function send(w, plainText) {
    const my = ++gen;
    data.consent = false;
    data.reading = true;
    data.readError = null;
    data.items = null;
    const key = photosKey();
    const body = {
      images: data.photos.map(function (p) { return { name: p.name, data: p.dataUrl }; }),
      consent: consentFor(dest, plainText), hint: data.hint, room: data.room,
    };
    ctx.api.photoImport(ctx.project, body).then(function (res) {
      if (my !== gen) return;
      res = res || {};
      data.reading = false;
      data.sentKey = key;
      data.items = (res.items || []).map(editable);
      data.document = res.document || null;
      data.note = res.note || '';
      w.rerender();
    }, function (e) {
      if (my !== gen) return;
      data.reading = false;
      data.readError = e || new Error('Could not read the photos');
      w.rerender();
    });
  }

  const read = {
    key: 'read',
    label: 'Read',
    render: function (body, d, w) {
      if (!d.reading && !d.readError && needsSend(d) && d.consent) send(w);
      if (d.reading) {
        body.appendChild(h('div', { class: 'pi-reading', role: 'status', 'data-field': 'read' }, [
          h('span', { class: 'pi-spin', 'aria-hidden': 'true' }),
          ' Reading ' + d.photos.length + (d.photos.length === 1 ? ' photo' : ' photos') + ' with ' + (dest ? (dest.label || dest.provider) : 'the model') + '\u2026',
        ]));
        return;
      }
      if (!d.readError && needsSend(d) && !d.consent) {
        body.appendChild(h('p', { class: 'pi-read-wait', role: 'status', 'data-field': 'read' }, 'Go back and confirm where the photos are sent; nothing has been sent for this set.'));
        return;
      }
      if (d.readError) {
        const e = d.readError;
        const unsupported = e.code === 'images_unsupported';
        body.appendChild(h('div', { class: 'pi-read-error', role: 'alert', 'data-code': e.code || '' }, [
          h('p', null, unsupported ? (e.message || 'This model does not accept images.') : 'Could not read the photos: ' + (e.message || 'unknown error')),
          unsupported ? h('p', { class: 'muted' }, 'An admin can pick a vision-capable model (or a separate photo model) under Settings \u203a Assistant.') : null,
          h('button', { type: 'button', id: 'pi-retry', 'data-field': 'read', 'data-plain': e.code === 'tools_unsupported' ? 'true' : null,
            onclick: function () { d.readError = null; send(w, e.code === 'tools_unsupported'); w.rerender(); } },
            e.code === 'tools_unsupported' ? 'Send again as plain text to ' + destName() : 'Send again to ' + destName()),
          h('p', { class: 'muted pi-retry-note' }, 'Sending again makes one more request with the same photos.'),
        ]));
        return;
      }
      const n = d.items.length;
      body.appendChild(h('p', { class: 'pi-read-ok', role: 'status', 'data-field': 'read' }, n
        ? 'Found ' + n + (n === 1 ? ' item' : ' items') + '. Check them on the next step; nothing is saved yet.'
        : 'No equipment was found in the photos.'));
      if (d.note) body.appendChild(h('p', { class: 'pi-note muted' }, d.note));
    },
    validate: function (d) {
      if (d.reading || !d.items) return { read: 'Waiting for the model\u2026' };
      if (d.readError) return { read: 'The photos could not be read' };
      if (!d.items.length) return { read: 'Nothing to review; go back and try clearer photos' };
      return {};
    },
  };

  // ------------------------------------------------------------ step 3: check items

  const check = {
    key: 'check',
    label: 'Check items',
    render: function (body, d, w) {
      const kinds = kindsOf(ctx);
      const st = h('select', { id: 'pi-status', name: 'status' }, STATUS_OPTIONS.map(function (o) { return h('option', { value: o[0] }, o[1]); }));
      st.value = d.status;
      st.addEventListener('change', function () { d.status = st.value; });
      body.appendChild(h('div', { class: 'pi-check-head' }, [
        h('p', { class: 'muted' }, 'Fix anything the model misread. Units with their own serial or asset tag become separate devices; identical units are kept as one device with a quantity.'),
        fld('Status for new devices', st),
      ]));
      const list = h('div', { class: 'pi-items' });
      body.appendChild(list);
      function draw() {
        list.innerHTML = '';
        d.items.forEach(function (it, i) { list.appendChild(card(it, i)); });
      }
      function input(it, i, key, attrs) {
        const tag = attrs && attrs.rows ? 'textarea' : 'input';
        const el = h(tag, Object.assign({ name: 'item-' + i + '-' + key, 'data-key': key }, attrs || {}));
        el.value = it[key] === null || it[key] === undefined ? '' : String(it[key]);
        el.addEventListener('input', function () { it[key] = el.value; refresh(el); });
        return el;
      }
      function refresh(el) {
        const c = el.closest('.pi-item');
        const i = Number(c.getAttribute('data-index'));
        const p = c.querySelector('.pi-plan');
        if (p) p.textContent = d.items[i].keep === false ? 'Skipped' : 'Creates ' + planText(d.items[i]);
      }
      function card(it, i) {
        const keep = h('input', { type: 'checkbox', name: 'item-' + i + '-keep', class: 'pi-keep' });
        keep.checked = it.keep !== false;
        keep.addEventListener('change', function () { it.keep = keep.checked; c.classList.toggle('pi-skipped', !keep.checked); refresh(keep); w.revalidate(); });
        const kind = h('select', { name: 'item-' + i + '-kind' }, kinds.map(function (k) { return h('option', { value: k }, k.replace(/_/g, ' ')); }));
        kind.value = kinds.indexOf(it.kind) >= 0 ? it.kind : 'other';
        kind.addEventListener('change', function () { it.kind = kind.value; });
        const low = it.confidence === 'low';
        const c = h('fieldset', { class: 'pi-item' + (it.keep === false ? ' pi-skipped' : '') + (low ? ' pi-low' : ''), 'data-index': String(i) }, [
          h('legend', null, [h('label', null, [keep, ' Add ', h('strong', null, it.name || 'New item')]),
            low ? h('span', { class: 'pi-conf', title: 'The model was unsure about this item' }, 'check carefully') : null]),
          h('div', { class: 'pi-grid' }, [
            fld('Name', input(it, i, 'name', { required: true }), 'pi-wide'),
            fld('Manufacturer', input(it, i, 'manufacturer')),
            fld('Model', input(it, i, 'model')),
            fld('Kind', kind),
            fld('Quantity', input(it, i, 'quantity', { type: 'number', min: '1', max: '500', step: '1', inputmode: 'numeric' })),
            fld('Serial numbers (one per line)', input(it, i, 'serials', { rows: '2', spellcheck: 'false' })),
            fld('Asset tags (one per line)', input(it, i, 'asset_tags', { rows: '2', spellcheck: 'false' })),
            fld('Unit cost', input(it, i, 'unit_cost', { type: 'number', min: '0', step: '0.01', inputmode: 'decimal' })),
            fld('Currency', input(it, i, 'currency', { maxlength: '3', placeholder: 'USD' })),
            fld('Vendor', input(it, i, 'vendor')),
            fld('Purchased', input(it, i, 'purchase_date', { placeholder: 'YYYY-MM-DD' })),
            fld('PO', input(it, i, 'po')),
            fld('Notes', input(it, i, 'notes'), 'pi-wide'),
          ]),
          h('p', { class: 'pi-plan', 'aria-live': 'polite' }, it.keep === false ? 'Skipped' : 'Creates ' + planText(it)),
        ]);
        return c;
      }
      draw();
      body.appendChild(h('button', { type: 'button', id: 'pi-add-row', class: 'small', onclick: function () {
        d.items.push(blankItem());
        draw();
        w.markDirty();
        w.revalidate();
      } }, 'Add an item'));
    },
    validate: function (d) {
      const e = {};
      let kept = 0;
      (d.items || []).forEach(function (it, i) {
        if (it.keep === false) return;
        kept += 1;
        const ie = itemErrors(it);
        Object.keys(ie).forEach(function (k) { e['item-' + i + '-' + k] = ie[k]; });
      });
      if (!kept) e._ = 'Keep at least one item';
      return e;
    },
  };

  return openWizard(ctx, {
    key: 'photo-import',
    title: 'Import from photos',
    data: data,
    steps: [photos, read, check],
    reviewLabel: 'Review',
    discardText: 'Discard the photos and the items read from them?',
    submitLabel: function (d) { const t = planTotals(cleanItems(d.items)); return 'Add ' + t.devices + (t.devices === 1 ? ' device' : ' devices'); },
    busyLabel: 'Adding\u2026',
    review: function (d) {
      const items = cleanItems(d.items);
      const t = planTotals(items);
      return h('div', { class: 'pi-review' }, [
        h('p', null, 'Adds ' + t.devices + (t.devices === 1 ? ' device' : ' devices') + ' (' + t.units + (t.units === 1 ? ' unit' : ' units') + ') to ' + roomLabel(ctx, d.room) + ' as ' +
          (STATUS_OPTIONS.filter(function (o) { return o[0] === d.status; })[0] || STATUS_OPTIONS[0])[1].toLowerCase() + '. One undo step.'),
        h('ul', { class: 'pi-review-list' }, items.map(function (it) {
          return h('li', null, [h('strong', null, it.name), ' \u2014 ' + planText(it)]);
        })),
      ]);
    },
    submit: function (d) {
      const items = cleanItems(d.items);
      const flush = ctx.flush ? Promise.resolve(ctx.flush()).catch(function () { return null; }) : Promise.resolve(null);
      return flush.then(function () {
        return ctx.api.photoImportApply(ctx.project, { items: items, room: d.room, status: d.status, base_revision: store.revision });
      }).then(function (res) {
        res = res || {};
        const ops = res.ops || [];
        let inverse = null;
        try { inverse = ops.length ? invertOps(store.doc, ops) : null; } catch (e) { inverse = null; }
        try { if (ops.length) store.applyRemote(ops, 'remote'); } catch (e) { /* the reload below brings the server doc */ }
        if (typeof res.revision === 'number' && store.setRevision) store.setRevision(res.revision);
        if (ctx.reload) Promise.resolve(ctx.reload()).catch(function () { return null; });
        const n = (res.devices || []).length;
        const t = ctx.toast ? ctx.toast('Added ' + n + (n === 1 ? ' device' : ' devices') + ' from photos', 'ok') : null;
        if (t && t.appendChild && inverse && inverse.length) {
          t.appendChild(h('button', { type: 'button', class: 'small pi-undo', onclick: function (ev) {
            ev.stopPropagation();
            t.remove();
            if (ctx.commit(inverse, 'Undo: photo import')) ctx.toast('Undone', 'ok');
          } }, 'Undo'));
        }
        d.applied = res;
        return res;
      }, function (e) {
        if (e && (e.status === 423 || e.code === 'locked')) throw new Error('Editing is locked; unlock the project in Settings first.');
        throw e;
      });
    },
    result: function (res) {
      const n = res && res.devices ? res.devices.length : 0;
      return { text: 'Added ' + n + (n === 1 ? ' device' : ' devices') + ' (' + ((res && res.units) || 0) + ' units) to inventory.' };
    },
    onClose: function () {
      gen += 1;
      data.photos = [];
      data.items = null;
    },
  }).then(function (v) {
    if (opts.onDone && v) opts.onDone(v);
    return v;
  });
}
