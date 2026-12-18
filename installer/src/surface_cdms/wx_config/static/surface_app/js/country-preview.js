(() => {
  const el = id => document.getElementById(id);
  const catalog = JSON.parse(el('country-data').textContent);
  const defaults = JSON.parse(el('default-brand').textContent);
  const fields = el('installation').elements;
  const select = fields.selected_country;
  const locations = Object.values(catalog);
  const note = el('map-note');
  const edit = el('geo-edit');
  const centre = () => [Number(fields.map_latitude.value), Number(fields.map_longitude.value)];
  const position = item => [Number(item.country_center_lat), Number(item.country_center_lng)];
  let map, group, boundary, pin, editing = false, generation = 0;

  function describe() {
    el('geo-centre').textContent = centre().map(x => x.toFixed(5)).join(', ') + ' · ' + fields.map_zoom.value;
  }

  function fill(keepCentre) {
    const item = catalog[select.value];
    el('geo-selection').hidden = el('geo-settings').hidden = !item;
    el('geo-empty').hidden = !!item;
    for (const key of Object.keys(locations[0].fields)) {
      fields[key].value = item ? item.fields[key] : '';
      fields[key].readOnly = true;
    }
    if (!keepCentre || !item || !fields.map_latitude.value || !fields.map_longitude.value ||
        !fields.map_zoom.value || !centre().every(Number.isFinite)) {
      fields.map_latitude.value = item?.country_center_lat || '';
      fields.map_longitude.value = item?.country_center_lng || '';
      fields.map_zoom.value = item?.map_zoom || '';
    }
    const brand = item ? item.brand : defaults;
    el('wizard-brand').style.backgroundImage = 'url("' + brand.logo + '")';
    document.querySelector('link[rel="icon"]').href = brand.icon;
    if (!item) return;
    el('country-logo').src = brand.logo;
    el('country-logo').alt = 'SURFACE · ' + item.name;
    el('geo-location').textContent = item.name + ' · ' + item.notation;
    const offset = Number(item.timezone_offset);
    const minutes = String(Math.abs(offset) % 60).padStart(2,'0');
    el('geo-zone').textContent = item.timezone_name + ' · UTC' + (offset < 0 ? '−' : '+') +
      Math.floor(Math.abs(offset)/60) + ':' + minutes;
    describe();
  }

  function setEditing(value) {
    editing = value;
    edit.textContent = value ? 'Done editing' : 'Edit centre & zoom';
    edit.setAttribute('aria-pressed', String(value));
    note.textContent = value ? 'Click to set the centre. Use + or − to set the starting zoom.' : '';
  }

  function clearMap() {
    generation++;
    setEditing(false);
    if (pin) pin.remove();
    if (boundary) boundary.remove();
    pin = boundary = null;
    group.remove();
  }

  function overview() {
    clearMap();
    group.addTo(map);
    map.fitBounds(locations.map(position), {padding:[30,30], maxZoom:7, animate:false});
  }

  function icon(active) {
    return L.divIcon({className:'country-pin' + (active ? ' selected' : ''), iconSize:[18,18]});
  }

  async function focusCountry() {
    const item = catalog[select.value];
    if (!item) return overview();
    clearMap();
    const id = generation;
    map.setView(centre(), Number(fields.map_zoom.value), {animate:false});
    if (!editing) {
      const b = item.spatial_analysis;
      map.fitBounds(L.latLngBounds([+b.INITIAL_LATITUDE,+b.INITIAL_LONGITUDE],
        [+b.FINAL_LATITUDE,+b.FINAL_LONGITUDE]).extend(centre()), {padding:[25,25],animate:false});
    }
    pin = L.marker(centre(), {icon:icon(true), title:item.name}).addTo(map);
    try {
      const data = await fetch(item.shape).then(r => r.json());
      if (id !== generation) return;
      boundary = L.geoJSON(data, {interactive:false, style:{
        color:'#1c658c', weight:1.1, fillColor:'#4db7a7', fillOpacity:.45
      }}).addTo(map);
    } catch {
      if (id === generation) note.textContent = 'Boundary preview unavailable. Check the country files.';
    }
  }

  window.showCountries = () => {
    if (map) { map.invalidateSize(); return; }
    if (!window.L || !L.markerClusterGroup) {
      note.textContent = 'Map unavailable. Select a location from the list.';
      edit.disabled = true;
      return;
    }
    map = L.map('country-map', {minZoom:0,maxZoom:15,scrollWheelZoom:false,preferCanvas:true,
      zoomSnap:1,zoomAnimation:false,worldCopyJump:false});
    map.attributionControl.addAttribution('Natural Earth');
    map.createPane('land').style.zIndex = 250;
    fetch(el('country-map').dataset.land).then(r => r.json()).then(data => {
      L.geoJSON(data,{pane:'land',interactive:false,style:{color:'#aabbb6',weight:1,
        fillColor:'#fbf9ee',fillOpacity:1}}).addTo(map);
    }).catch(() => {note.textContent = 'Base map unavailable. Markers are still selectable.';});
    group = L.markerClusterGroup({
      animate:false, showCoverageOnHover:false, maxClusterRadius:30, disableClusteringAtZoom:11,
      iconCreateFunction:cluster => L.divIcon({className:'country-cluster',
        html:String(cluster.getChildCount()),iconSize:[32,32]})
    });
    for (const item of locations) {
      const point = L.marker(position(item), {icon:icon(false),title:item.name,alt:item.name});
      const label = document.createElement('span');
      label.textContent = item.name;
      point.bindTooltip(label, {direction:'top', offset:[0,-10]});
      point.on('click', () => {
        if (select.value === item.notation) focusCountry();
        else {
          select.value = item.notation;
          select.dispatchEvent(new Event('change',{bubbles:true}));
        }
      });
      group.addLayer(point);
    }
    map.on('click', event => {
      if (!editing || !pin) return;
      const point = event.latlng.wrap();
      pin.setLatLng(point);
      fields.map_latitude.value = point.lat.toFixed(6);
      fields.map_longitude.value = point.lng.toFixed(6);
      describe();
    });
    map.on('zoomend', () => {
      if (!editing) return;
      fields.map_zoom.value = map.getZoom();
      describe();
    });
    focusCountry();
  };
  el('geo-list').querySelectorAll('button').forEach(button => {
    button.onclick = () => {
      select.value = button.dataset.country;
      select.dispatchEvent(new Event('change', {bubbles:true}));
      select.focus({preventScroll:true});
    };
  });
  select.addEventListener('change', () => { fill(false); if (map) focusCountry(); });
  el('overview').onclick = () => { if (map) overview(); };
  el('geo-reset').onclick = () => { fill(false); if (map) focusCountry(); };
  edit.onclick = () => {
    if (!map) return;
    if (!editing) { focusCountry(); map.setView(centre(), Number(fields.map_zoom.value), {animate:false}); setEditing(true); }
    else { setEditing(false); map.setView(centre(), Number(fields.map_zoom.value)); }
  };
  fill(true);
})();
