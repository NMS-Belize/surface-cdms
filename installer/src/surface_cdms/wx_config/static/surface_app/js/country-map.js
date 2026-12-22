(() => {
  const el = id => document.getElementById(id);
  const catalog = JSON.parse(el('country-data').textContent);
  const defaults = JSON.parse(el('default-brand').textContent);
  const vm = window.setupWizard;
  const fields = vm.f;
  const locations = Object.values(catalog);
  const note = el('map-note');
  const edit = el('geo-edit');
  const centre = () => [Number(fields.map_latitude), Number(fields.map_longitude)];
  const position = item => [Number(item.country_center_lat), Number(item.country_center_lng)];
  let map, group, boundary, pin, editing = false, generation = 0;

  const markers = new Map();
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const focusButton = el('focus-country');
  let selected = fields.selected_country;
  let pending;
  let cachedShape;
  const title = item => window.surfaceText?.(item.name) || item.name;

  function updateViews(all) {
    vm.overviewMode = all;
    // Browsing the region keeps the chosen profile and its edited values.
    el('geo-selection').hidden = all;
    // Fit bounds using the new viewport as soon as the details strip changes.
    map?.invalidateSize({animate:false, pan:false});
  }

  function labelMarker(marker, item) {
    const name = title(item);
    marker.options.title = marker.options.alt = name;
    const node = marker.getElement();
    if (node) {
      node.title = name;
      node.setAttribute('aria-label',name);
    }
    const label = document.createElement('span');
    label.textContent = name;
    if (marker.getTooltip()) marker.setTooltipContent(label);
    else marker.bindTooltip(label,{direction:'top',offset:[0,-10]});
  }

  function translateMap() {
    if (!map) return;
    el('country-map').setAttribute('aria-label',window.surfaceText('Map of supported countries'));
    for (const [key,text] of [['in','Zoom in'],['out','Zoom out']]) {
      const button = el('country-map').querySelector('.leaflet-control-zoom-'+key);
      button.title = window.surfaceText(text);
      button.setAttribute('aria-label',button.title);
    }
    for (const [code, point] of markers) labelMarker(point,catalog[code]);
    if (pin) labelMarker(pin,catalog[fields.selected_country]);
  }
  document.addEventListener('surface-language-change',translateMap);

  function describe() {
    el('geo-centre').textContent = centre().map(x => x.toFixed(5)).join(', ') + ' · ' + fields.map_zoom;
  }

  function fill(keepCentre, preserveTopic = false) {
    const item = catalog[fields.selected_country];
    el('geo-selection').hidden = el('geo-settings').hidden = !item;
    for (const key of Object.keys(locations[0].fields)) {
      if (key === 'wis2box_topic_hierarchy' && preserveTopic) continue;
      fields[key] = item ? item.fields[key] : '';

    }
    if (!keepCentre || !item || !fields.map_latitude || !fields.map_longitude ||
        !fields.map_zoom || !centre().every(Number.isFinite)) {
      fields.map_latitude = item?.country_center_lat ?? '';
      fields.map_longitude = item?.country_center_lng ?? '';
      fields.map_zoom = item?.map_zoom ?? '';
    }
    const brand = item ? item.brand : defaults;
    window.showSurfaceLogo(vm.demo ? vm.demoBrand.logo : brand.logo);
    if (item && !vm.validTopic) el('geo-settings').open = true;
    if (!item) return;
    el('country-logo').src = brand.logo;
    el('country-logo').alt = 'SURFACE · ' + item.name;

    const offset = Number(item.timezone_offset);
    const minutes = String(Math.abs(offset) % 60).padStart(2,'0');
    el('geo-zone').textContent = item.timezone_name + ' · UTC' + (offset < 0 ? '−' : '+') +
      Math.floor(Math.abs(offset)/60) + ':' + minutes;
    describe();
  }

  function setEditing(value) {
    editing = value;
    vm.editing = value;
    edit.setAttribute('aria-pressed', String(value));
    note.textContent = value ? 'Click to set the centre. Use + or − to set the starting zoom.' : '';
  }

  // Highlight the visible cluster when a small island shares a marker.
  // Browsing the list must never move the map or change submitted data.
  let preview;
  window.previewLocation = code => {
    preview?.classList.remove('location-preview');
    preview = null;
    if (!group || !map.hasLayer(group) || !markers.has(code)) return;
    preview = group.getVisibleParent(markers.get(code))?.getElement();
    preview?.classList.add('location-preview');
  };

  function clearMap() {
    window.previewLocation(null);
    generation++;
    pending?.abort();
    pending = null;
    setEditing(false);
    if (map.getZoom() !== undefined) map.stop();
    if (pin) pin.remove();
    if (boundary) boundary.remove();
    pin = boundary = null;
    group.remove();
  }

  function overview() {
    clearMap();
    updateViews(true);
    for (const [code,marker] of markers) {
      marker.setIcon(icon(code === fields.selected_country));
    }
    group.addTo(map);
    map.fitBounds(locations.map(position), {padding:[30,30], maxZoom:7, animate:false});
  }

  function icon(active) {
    return L.divIcon({className:'country-pin' + (active ? ' selected' : ''), iconSize:[18,18]});
  }

  async function focusCountry({editMode=false, animate=true} = {}) {
    const item = catalog[fields.selected_country];
    if (!item) return overview();
    clearMap();
    updateViews(false);
    const id = generation;
    const b = item.spatial_analysis;
    const bounds = L.latLngBounds([+b.INITIAL_LATITUDE,+b.INITIAL_LONGITUDE],
      [+b.FINAL_LATITUDE,+b.FINAL_LONGITUDE]).extend(centre());
    const padding = [18,18];
    // Overview zoom is purely visual. Only explicit edits change the saved view.
    if (editMode) {
      map.setView(centre(), Number(fields.map_zoom), {animate:false});
      setEditing(true);
    } else if (animate && map.getZoom() !== undefined && !reduceMotion.matches) {
      map.flyToBounds(bounds,{padding,duration:0.55});
    } else {
      map.fitBounds(bounds,{padding,animate:false});
    }
    pin = L.marker(centre(), {icon:icon(true),title:title(item)}).addTo(map);
    labelMarker(pin,item);
    try {
      // Bound memory to one country and cancel obsolete downloads on fast changes.
      if (cachedShape?.url !== item.shape) {
        cachedShape = null;
        pending = new AbortController();
        const response = await fetch(item.shape,{signal:pending.signal});
        if (!response.ok) throw Error('Missing boundary');
        const data = await response.json();
        if (id !== generation) return;
        cachedShape = {url:item.shape,data};
        pending = null;
      }
      boundary = L.geoJSON(cachedShape.data, {interactive:false, style:{
        color:'#006970', weight:1.8, fillColor:'#179587', fillOpacity:.29
      }}).addTo(map);
    } catch {
      if (id === generation) {
        cachedShape = null;
        note.textContent = 'Boundary preview unavailable. Check the country files.';
      }
    }
  }

  window.showCountries = () => {
    if (map) { map.invalidateSize(); return; }
    if (!window.L || !L.markerClusterGroup) {
      note.textContent = 'Map unavailable. Select a location from the list.';
      edit.disabled = true;
      return;
    }
    document.querySelector('.country-views').hidden = false;
    map = L.map('country-map', {minZoom:0,maxZoom:15,scrollWheelZoom:false,preferCanvas:true,
      zoomSnap:1,zoomAnimation:false,worldCopyJump:false});
    // Wrapped translations can also change the footer height after Vue renders.
    if (window.ResizeObserver) {
      new ResizeObserver(() => {
        if (map.getContainer().clientHeight) map.invalidateSize({animate:false});
      }).observe(map.getContainer());
    }
    // Keep the packaged atlas below the live tiles. Country boundaries and
    // marker controls remain available even if the tile host is unreachable.
    map.createPane('land').style.zIndex = 150;
    const credit = '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>';
    const url = el('country-map').dataset.tiles;
    const tiles = url && L.tileLayer(url,{attribution:credit,maxZoom:15});
    let atlas, timer, errors = 0;
    function offline() {
      clearTimeout(timer);
      if (tiles) tiles.remove();
      map.attributionControl.addAttribution('Natural Earth');
      if (atlas && !map.hasLayer(atlas)) atlas.addTo(map);
    }
    fetch(el('country-map').dataset.land).then(r => r.json()).then(data => {
      atlas = L.geoJSON(data,{pane:'land',interactive:false,style:{color:'#aabbb6',weight:1,
        fillColor:'#fbf9ee',fillOpacity:1}});
      if (!tiles || !map.hasLayer(tiles)) atlas.addTo(map);
    }).catch(() => { if (!tiles || !map.hasLayer(tiles)) note.textContent = 'Base map unavailable. Markers are still selectable.'; });
    if (tiles) {
      tiles.on('loading', () => {
        errors = 0;
        clearTimeout(timer);
        timer = setTimeout(offline, 20000);
      });
      tiles.on('load', () => { clearTimeout(timer); if (errors) setTimeout(offline, 0); });
      tiles.on('tileerror', () => { errors++; });
      tiles.addTo(map);
    } else offline();
    group = L.markerClusterGroup({
      animate:false, showCoverageOnHover:false, maxClusterRadius:30, disableClusteringAtZoom:11,
      iconCreateFunction:cluster => L.divIcon({className:'country-cluster',
        html:String(cluster.getChildCount()),iconSize:[32,32]})
    });
    for (const item of locations) {
      const point = L.marker(position(item), {icon:icon(false),title:item.name,alt:item.name});
      markers.set(item.notation,point);
      point.on('add',()=>labelMarker(point,item));
      point.on('click', () => {
        vm.choose(item.notation);
      });
      group.addLayer(point);
    }
    map.on('click', event => {
      if (!editing || !pin) return;
      const point = event.latlng.wrap();
      pin.setLatLng(point);
      fields.map_latitude = point.lat.toFixed(6);
      fields.map_longitude = point.lng.toFixed(6);
      describe();
    });
    map.on('zoomend', () => {
      if (!editing) return;
      fields.map_zoom = Math.round(map.getZoom());
      describe();
    });
    translateMap();
    focusCountry({animate:false});
  };
  window.countryChanged = code => {
    if (selected !== code) {
      selected=code;
      fill(false);
    }
    if (map) focusCountry();
    else updateViews(false);
  };
  el('overview').onclick = () => { if (map) overview(); };
  focusButton.onclick = () => { if (map) focusCountry(); };
  el('geo-reset').onclick = () => { fill(false, true); if (map) focusCountry(); };
  edit.onclick = () => {
    if (!map) return;
    if (!editing) focusCountry({editMode:true});
    else {
      setEditing(false);
      map.setView(centre(), Number(fields.map_zoom), {animate:false});
    }
  };
  vm.$watch('demo', demo => {
    const brand = catalog[fields.selected_country]?.brand || defaults;
    window.showSurfaceLogo(demo ? vm.demoBrand.logo : brand.logo);
  });
  fill(true, !!selected && (vm.errors.length > 0 || !!fields.wis2box_topic_hierarchy));
})();
