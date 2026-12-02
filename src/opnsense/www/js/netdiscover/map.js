/* global cytoscape, $ */

(function () {
  'use strict';

  var API_GRAPH = '/api/netdiscover/topology/graph';
  var API_TRACE = '/api/netdiscover/topology/trace';
  var API_REFRESH = '/api/netdiscover/topology/refresh';
  var REFRESH_MS = 60000;

  var ROLE_COLORS = {
    gateway: '#c0392b',
    internet: '#34495e',
    upstream: '#5d6d7e',
    interface: '#8e6bbf',
    router: '#e67e22',
    switch: '#16a085',
    ap: '#2e9fd6'
  };
  var CATEGORY_COLORS = {
    Network: '#16a085',
    Computer: '#3b78c4',
    Mobile: '#4cae4c',
    Printer: '#9b59b6',
    Storage: '#8d6e63',
    Camera: '#d81b60',
    Media: '#f06a35',
    IoT: '#1fa89a',
    Other: '#7f8c8d',
    Unknown: '#95a5a6'
  };
  var TAG_PALETTE = ['#3b78c4', '#4cae4c', '#e67e22', '#9b59b6', '#d81b60', '#16a085', '#8d6e63', '#c0a000', '#2e9fd6', '#e74c3c'];
  var NO_TAG_COLOR = '#95a5a6';

  var ICONS = {
    gateway: '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M3 10h18M3 15h18M9 5v5M15 10v5M9 15v4"/>',
    router: '<rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 17h.01M11 17h.01M7 14V9M17 14V9M12 14V6"/>',
    switch: '<rect x="2" y="9" width="20" height="7" rx="1.5"/><path d="M6 12.5h.01M10 12.5h.01M14 12.5h.01M18 12.5h.01"/>',
    ap: '<path d="M2 9a15 15 0 0 1 20 0M5.5 12.5a10 10 0 0 1 13 0M9 16a5 5 0 0 1 6 0"/><circle cx="12" cy="19.5" r="1"/>',
    internet: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
    interface: '<circle cx="12" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="19" r="2"/><path d="M12 7v5M12 12L5 17M12 12l7 5"/>',
    Computer: '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4"/>',
    Mobile: '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    Printer: '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="1.5"/><rect x="7" y="14" width="10" height="7"/>',
    Storage: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>',
    Camera: '<rect x="2" y="7" width="14" height="10" rx="2"/><path d="M16 11l6-3v8l-6-3z"/>',
    Media: '<rect x="2" y="5" width="20" height="13" rx="2"/><path d="M8 21h8"/>',
    IoT: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
    Other: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01"/>'
  };
  ICONS.Network = ICONS.router;
  ICONS.Unknown = ICONS.Other;
  ICONS.upstream = ICONS.router;

  var state = {
    cy: null,
    graph: null,
    signature: '',
    selectedId: null,
    colorBy: 'type',
    layout: 'radial',
    labelMode: 'name',
    tagOrder: [],
    filters: { search: '', category: '', tag: '', conn: 'active' },
    timer: null
  };

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function el(id) {
    return document.getElementById(id);
  }

  function hashString(str) {
    var h = 0;
    for (var i = 0; i < str.length; i++) {
      h = ((h << 5) - h + str.charCodeAt(i)) | 0;
    }
    return Math.abs(h);
  }

  function tagColor(tag) {
    var t = String(tag).toLowerCase();
    var idx = state.tagOrder.indexOf(t);
    return TAG_PALETTE[(idx >= 0 ? idx : hashString(t)) % TAG_PALETTE.length];
  }

  function iconKey(n) {
    if (ROLE_COLORS[n.role] && ICONS[n.role]) {
      return n.role;
    }
    if (n.kind === 'hop_unknown') {
      return 'Other';
    }
    return ICONS[n.category] ? n.category : 'Other';
  }

  function iconUri(key) {
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#fff" ' +
      'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + (ICONS[key] || ICONS.Other) + '</svg>';
    return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
  }

  function nodeColor(n, colorBy) {
    if (ROLE_COLORS[n.role] && n.role !== 'router' && n.role !== 'switch' && n.role !== 'ap') {
      return ROLE_COLORS[n.role];
    }
    if (colorBy === 'tag') {
      return n.tags && n.tags.length ? tagColor(n.tags[0]) : NO_TAG_COLOR;
    }
    if (ROLE_COLORS[n.role]) {
      return ROLE_COLORS[n.role];
    }
    return CATEGORY_COLORS[n.category] || CATEGORY_COLORS.Unknown;
  }

  function nodeLabel(n, mode) {
    if (n.kind === 'device' || n.kind === 'hop') {
      if (mode === 'ip') {
        return n.ip || n.label;
      }
      if (mode === 'both' && n.ip && n.label !== n.ip) {
        return n.label + '\n' + n.ip;
      }
    }
    return n.label || n.ip || n.id;
  }

  function nodeSize(n) {
    if (n.role === 'gateway') { return 70; }
    if (n.role === 'internet' || n.role === 'upstream') { return 48; }
    if (n.role === 'interface') { return 54; }
    if (n.role === 'router' || n.role === 'switch' || n.role === 'ap') { return 46; }
    return 40;
  }

  function nodeData(n) {
    var key = iconKey(n);
    var d = {
      id: n.id,
      raw: n,
      role: n.role,
      kind: n.kind,
      label: nodeLabel(n, state.labelMode),
      color: nodeColor(n, state.colorBy),
      icon: iconUri(key),
      size: nodeSize(n),
      conn: n.connection_state || 'online'
    };
    return d;
  }

  function cyStyle() {
    return [
      {
        selector: 'node',
        style: {
          'background-color': 'data(color)',
          'background-image': 'data(icon)',
          'background-fit': 'none',
          'background-width': '58%',
          'background-height': '58%',
          'background-position-x': '50%',
          'background-position-y': '50%',
          'background-clip': 'none',
          'width': 'data(size)',
          'height': 'data(size)',
          'label': 'data(label)',
          'font-size': 11,
          'color': '#333',
          'text-valign': 'bottom',
          'text-margin-y': 4,
          'text-wrap': 'wrap',
          'text-max-width': 110,
          'text-background-color': '#fff',
          'text-background-opacity': 0.75,
          'text-background-padding': 1,
          'border-width': 2,
          'border-color': '#ffffff',
          'min-zoomed-font-size': 7
        }
      },
      { selector: 'node[role = "gateway"]', style: { 'font-size': 14, 'font-weight': 'bold', 'border-width': 3, 'border-color': '#7b241c' } },
      { selector: 'node[role = "interface"]', style: { 'shape': 'round-rectangle', 'font-weight': 'bold' } },
      { selector: 'node[kind = "hop"], node[kind = "hop_unknown"]', style: { 'border-style': 'dashed', 'border-color': '#555' } },
      { selector: 'node[conn = "offline"], node[conn = "missing"]', style: { 'opacity': 0.5, 'border-style': 'dashed', 'border-color': '#999' } },
      { selector: 'node[conn = "gone"]', style: { 'opacity': 0.28 } },
      { selector: 'node.hidden', style: { 'display': 'none' } },
      { selector: 'edge.hidden', style: { 'display': 'none' } },
      {
        selector: 'edge',
        style: { 'width': 1.6, 'line-color': '#b8c2cc', 'curve-style': 'bezier', 'opacity': 0.9 }
      },
      { selector: 'edge[kind = "l3"]', style: { 'line-color': '#e67e22', 'width': 2.2, 'target-arrow-shape': 'triangle', 'target-arrow-color': '#e67e22', 'arrow-scale': 0.8 } },
      { selector: 'edge[kind = "wifi"]', style: { 'line-style': 'dashed', 'line-color': '#2e9fd6', 'width': 1.8 } },
      { selector: 'edge[kind = "uplink"]', style: { 'line-color': '#6c7a89', 'width': 3 } },
      { selector: 'edge[kind = "segment"]', style: { 'line-color': '#c9d1d9' } },
      { selector: 'node:selected', style: { 'border-width': 4, 'border-color': '#f1c40f', 'overlay-opacity': 0 } },
      { selector: 'edge.path', style: { 'line-color': '#f1c40f', 'width': 4, 'target-arrow-color': '#f1c40f', 'z-index': 9 } },
      { selector: 'node.path', style: { 'border-color': '#f1c40f', 'border-width': 3 } }
    ];
  }

  /* ---------- graph helpers ---------- */

  function buildAdjacency(nodes, edges, visible) {
    var adj = {};
    nodes.forEach(function (n) { adj[n.id] = []; });
    edges.forEach(function (e) {
      if (!adj[e.source] || !adj[e.target]) { return; }
      if (visible && (!visible[e.source] || !visible[e.target])) { return; }
      adj[e.source].push(e.target);
      adj[e.target].push(e.source);
    });
    return adj;
  }

  function spanningTree(nodes, edges, rootId, visible) {
    var adj = buildAdjacency(nodes, edges, visible);
    var parent = {};
    var depth = {};
    var children = {};
    nodes.forEach(function (n) { children[n.id] = []; });
    if (!adj[rootId]) { return { parent: parent, depth: depth, children: children, order: [] }; }
    depth[rootId] = 0;
    var queue = [rootId];
    var order = [];
    while (queue.length) {
      var cur = queue.shift();
      order.push(cur);
      adj[cur].slice().sort().forEach(function (nxt) {
        if (depth[nxt] === undefined) {
          depth[nxt] = depth[cur] + 1;
          parent[nxt] = cur;
          children[cur].push(nxt);
          queue.push(nxt);
        }
      });
    }
    return { parent: parent, depth: depth, children: children, order: order };
  }

  function radialPositions(tree, rootId) {
    var SPACING = 70;
    var RING = 140;
    var weight = {};
    tree.order.slice().reverse().forEach(function (id) {
      var kids = tree.children[id];
      weight[id] = kids.length ? kids.reduce(function (s, k) { return s + weight[k]; }, 0) : 1;
    });
    var total = weight[rootId] || 1;
    var start = {};
    var sweep = {};
    var unit = Math.min(Math.PI * 2 / total, 0.32);
    sweep[rootId] = unit * total;
    start[rootId] = -Math.PI / 2 - sweep[rootId] / 2;
    var minAngle = {};
    tree.order.forEach(function (id) {
      var d = tree.depth[id];
      var cursor = start[id];
      tree.children[id].forEach(function (k) {
        start[k] = cursor;
        sweep[k] = sweep[id] * (weight[k] / weight[id]);
        cursor += sweep[k];
      });
      if (id !== rootId) {
        minAngle[d] = Math.min(minAngle[d] === undefined ? Infinity : minAngle[d], sweep[id]);
      }
    });
    var maxDepth = Math.max.apply(null, tree.order.map(function (id) { return tree.depth[id]; }).concat([0]));
    var radius = [0];
    for (var d = 1; d <= maxDepth; d++) {
      var need = minAngle[d] ? (SPACING * 0.6) / minAngle[d] : 0;
      radius[d] = Math.max(radius[d - 1] + RING, Math.min(need, total * SPACING / 2));
    }
    var pos = {};
    var staggerIdx = {};
    tree.order.forEach(function (id) {
      if (id === rootId) {
        pos[id] = { x: 0, y: 0 };
        return;
      }
      var a = start[id] + sweep[id] / 2;
      var r = radius[tree.depth[id]];
      var par = tree.parent[id];
      var sibs = tree.children[par];
      if (!tree.children[id].length && sibs.length > 10) {
        staggerIdx[par] = (staggerIdx[par] || 0) + 1;
        if (staggerIdx[par] % 2 === 0) { r += 46; }
      }
      pos[id] = { x: Math.cos(a) * r, y: Math.sin(a) * r };
    });
    return pos;
  }

  function treePositions(tree, rootId) {
    var X_STEP = 84;
    var Y_STEP = 140;
    var pos = {};
    var nextLeaf = 0;
    (function place(id) {
      var kids = tree.children[id];
      if (!kids.length) {
        pos[id] = { x: nextLeaf++ * X_STEP, y: tree.depth[id] * Y_STEP };
        return;
      }
      kids.forEach(place);
      var xs = kids.map(function (k) { return pos[k].x; });
      pos[id] = { x: (Math.min.apply(null, xs) + Math.max.apply(null, xs)) / 2, y: tree.depth[id] * Y_STEP };
    })(rootId);
    return pos;
  }

  /* ---------- filtering ---------- */

  function activeFilters() {
    var f = state.filters;
    return !!(f.search || f.category || f.tag);
  }

  function deviceMatches(n) {
    var f = state.filters;
    var conn = n.connection_state || 'online';
    if (f.conn === 'active' && conn === 'gone') { return false; }
    if (f.conn === 'online' && conn !== 'online') { return false; }
    if (f.conn === 'offline' && conn !== 'offline' && conn !== 'missing') { return false; }
    if (f.conn === 'gone' && conn !== 'gone') { return false; }
    if (f.category && (n.category || 'Unknown') !== f.category) { return false; }
    if (f.tag && (n.tags || []).indexOf(f.tag) === -1) { return false; }
    if (f.search) {
      var hay = [n.label, n.ip, n.mac, n.hostname, n.vendor, n.model, n.device_type, n.category, (n.tags || []).join(' ')]
        .join(' ').toLowerCase();
      if (hay.indexOf(f.search.toLowerCase()) === -1) { return false; }
    }
    return true;
  }

  function computeVisible(graph) {
    var tree = spanningTree(graph.nodes, graph.edges, graph.gateway_id);
    var byId = {};
    graph.nodes.forEach(function (n) { byId[n.id] = n; });
    var visible = {};
    visible[graph.gateway_id] = true;
    var strict = activeFilters();
    graph.nodes.forEach(function (n) {
      if (n.kind === 'device') {
        if (deviceMatches(n)) {
          var cur = n.id;
          while (cur !== undefined) {
            visible[cur] = true;
            cur = tree.parent[cur];
          }
        }
      } else if (!strict && (n.role === 'upstream' || n.role === 'internet')) {
        visible[n.id] = true;
      }
    });
    return visible;
  }

  /* ---------- rendering ---------- */

  function graphSignature(graph) {
    var ids = graph.nodes.map(function (n) { return n.id; }).sort().join('|');
    var eds = graph.edges.map(function (e) { return e.source + '>' + e.target; }).sort().join('|');
    return ids + '#' + eds;
  }

  function ensureCy() {
    if (state.cy) { return state.cy; }
    state.cy = cytoscape({
      container: el('nd_map'),
      elements: [],
      style: cyStyle(),
      minZoom: 0.15,
      maxZoom: 3,
      wheelSensitivity: 0.25,
      boxSelectionEnabled: false
    });
    state.cy.on('tap', 'node', function (evt) {
      selectNode(evt.target.id());
    });
    state.cy.on('tap', function (evt) {
      if (evt.target === state.cy) { clearSelection(); }
    });
    return state.cy;
  }

  function syncElements(graph) {
    var cy = ensureCy();
    var want = {};
    graph.nodes.forEach(function (n) { want[n.id] = true; });
    cy.batch(function () {
      cy.nodes().forEach(function (node) {
        if (!want[node.id()]) { cy.remove(node); }
      });
      graph.nodes.forEach(function (n) {
        var ex = cy.getElementById(n.id);
        if (ex.nonempty()) {
          ex.data(nodeData(n));
        } else {
          cy.add({ group: 'nodes', data: nodeData(n) });
        }
      });
      var edgeWant = {};
      graph.edges.forEach(function (e) {
        var id = 'e:' + e.source + '>' + e.target;
        edgeWant[id] = true;
        if (cy.getElementById(id).empty()) {
          cy.add({ group: 'edges', data: { id: id, source: e.source, target: e.target, kind: e.kind, rtt: e.rtt_ms } });
        }
      });
      cy.edges().forEach(function (edge) {
        if (!edgeWant[edge.id()]) { cy.remove(edge); }
      });
    });
  }

  function applyVisibility(graph) {
    var cy = state.cy;
    var visible = computeVisible(graph);
    state.visible = visible;
    cy.batch(function () {
      cy.nodes().forEach(function (node) {
        node.toggleClass('hidden', !visible[node.id()]);
      });
      cy.edges().forEach(function (edge) {
        edge.toggleClass('hidden', !(visible[edge.data('source')] && visible[edge.data('target')]));
      });
    });
    var visibleNodes = graph.nodes.filter(function (n) { return visible[n.id]; });
    var devs = visibleNodes.filter(function (n) { return n.kind === 'device'; }).length;
    el('nd_visible_count').textContent = devs + ' of ' + graph.stats.devices + ' devices shown';
    if (state.selectedId && !visible[state.selectedId]) { clearSelection(); }
  }

  function runLayout(graph, animate) {
    var cy = state.cy;
    var visible = state.visible;
    var vNodes = graph.nodes.filter(function (n) { return visible[n.id]; });
    var visibleEles = cy.elements().not('.hidden');
    if (state.layout === 'radial') {
      var tree = spanningTree(vNodes, graph.edges, graph.gateway_id, visible);
      var pos = radialPositions(tree, graph.gateway_id);
      cy.nodes().not('.hidden').forEach(function (node) {
        if (!pos[node.id()]) { pos[node.id()] = { x: 0, y: 0 }; }
      });
      visibleEles.layout({
        name: 'preset',
        positions: function (node) { return pos[node.id()]; },
        fit: true,
        padding: 40,
        animate: !!animate,
        animationDuration: 250
      }).run();
    } else if (state.layout === 'tree') {
      var ttree = spanningTree(vNodes, graph.edges, graph.gateway_id, visible);
      var tpos = treePositions(ttree, graph.gateway_id);
      visibleEles.layout({
        name: 'preset',
        positions: function (node) { return tpos[node.id()] || { x: 0, y: 0 }; },
        fit: true,
        padding: 40,
        animate: !!animate,
        animationDuration: 250
      }).run();
    } else {
      visibleEles.layout({
        name: 'cose',
        fit: true,
        padding: 40,
        animate: false,
        nodeRepulsion: function () { return 9000; },
        idealEdgeLength: function () { return 70; },
        randomize: true,
        numIter: 1200
      }).run();
    }
  }

  function render(graph, forceLayout) {
    var sig = graphSignature(graph);
    var changed = sig !== state.signature;
    state.graph = graph;
    state.signature = sig;
    syncElements(graph);
    applyVisibility(graph);
    if (changed || forceLayout) {
      runLayout(graph, false);
    }
    if (state.selectedId) { showDetails(state.selectedId); }
  }

  /* ---------- details panel ---------- */

  function nodeById(id) {
    var found = null;
    if (state.graph) {
      state.graph.nodes.forEach(function (n) { if (n.id === id) { found = n; } });
    }
    return found;
  }

  function fmtTime(ts) {
    if (!ts) { return '—'; }
    return new Date(ts * 1000).toLocaleString();
  }

  function row(label, value) {
    if (value === undefined || value === null || value === '') { return ''; }
    return '<tr><th>' + esc(label) + '</th><td>' + value + '</td></tr>';
  }

  function pathLabels(id) {
    var tree = spanningTree(state.graph.nodes, state.graph.edges, state.graph.gateway_id);
    var labels = [];
    var cur = id;
    var ids = [];
    while (cur !== undefined) {
      var n = nodeById(cur);
      labels.unshift(n ? n.label : cur);
      ids.unshift(cur);
      cur = tree.parent[cur];
    }
    return { labels: labels, ids: ids, tree: tree };
  }

  function highlightPath(ids) {
    var cy = state.cy;
    cy.elements().removeClass('path');
    for (var i = 0; i < ids.length; i++) {
      cy.getElementById(ids[i]).addClass('path');
      if (i > 0) {
        cy.getElementById(ids[i]).edgesWith(cy.getElementById(ids[i - 1])).addClass('path');
      }
    }
  }

  function showDetails(id) {
    var n = nodeById(id);
    var panel = el('nd_details');
    if (!n) { clearSelection(); return; }
    var p = pathLabels(id);
    highlightPath(p.ids);
    var kids = p.tree.children[id] || [];
    var color = nodeColor(n, state.colorBy);
    var html = '<div class="nd-detail-head" style="border-left:6px solid ' + color + '">' +
      '<div class="nd-detail-title">' + esc(n.label) + '</div>' +
      '<span class="label label-default">' + esc(n.role) + '</span> ' +
      (n.connection_state ? '<span class="label ' + connLabelClass(n.connection_state) + '">' + esc(n.connection_state) + '</span>' : '') +
      '</div><table class="table table-condensed nd-detail-table"><tbody>';
    html += row('IP', esc(n.ip));
    html += row('MAC', esc(n.mac));
    html += row('Hostname', esc(n.hostname));
    html += row('Vendor', esc(n.vendor));
    html += row('Model', esc(n.model));
    html += row('Type', esc(n.device_type));
    html += row('Category', esc(n.category));
    html += row('Interface', esc(n.interface));
    html += row('Subnet', esc(n.subnet));
    html += row('Via AP', esc(n.ap_name));
    html += row('Last seen', n.last_seen ? esc(fmtTime(n.last_seen)) : '');
    if (n.tags && n.tags.length) {
      html += row('Tags', n.tags.map(function (t) {
        return '<span class="label" style="background:' + tagColor(t) + '">' + esc(t) + '</span>';
      }).join(' '));
    }
    html += row('Hop depth', esc(n.depth));
    html += row('Connected below', kids.length ? esc(kids.length) + ' node(s)' : '');
    html += '</tbody></table>';
    html += '<div class="nd-detail-path"><b>Path to gateway</b><br>' +
      p.labels.slice().reverse().map(esc).join(' &rarr; ') + '</div>';
    if (n.trace) {
      html += '<div class="nd-detail-trace"><b>Traceroute</b> <small class="text-muted">' +
        esc(fmtTime(n.trace.collected_at)) + ' (' + esc(n.trace.method || '?') + ', ' +
        (n.trace.reached ? 'reached' : 'not reached') + ')</small>';
      if (n.trace.error) { html += '<div class="text-danger">' + esc(n.trace.error) + '</div>'; }
      html += '<table class="table table-condensed"><tbody>';
      (n.trace.hops || []).forEach(function (h) {
        html += '<tr><td>' + esc(h.ttl) + '</td><td>' + esc(h.ip || '*') + '</td><td>' +
          (h.rtt_ms !== null && h.rtt_ms !== undefined ? esc(h.rtt_ms) + ' ms' : '') + '</td></tr>';
      });
      html += '</tbody></table></div>';
    } else if (n.kind === 'device') {
      html += '<div class="text-muted nd-detail-trace">No traceroute stored. Hosts on a directly connected subnet are one hop by definition.</div>';
    }
    if (n.kind === 'device' && n.ip) {
      html += '<button class="btn btn-xs btn-primary" id="nd_trace_btn" data-ip="' + esc(n.ip) + '">' +
        '<i class="fa fa-random"></i> Trace now</button> ';
      html += '<a class="btn btn-xs btn-default" href="/ui/netdiscover/">Open inventory</a>';
      html += '<span id="nd_trace_status" class="text-muted" style="margin-left:8px"></span>';
    }
    panel.innerHTML = html;
    panel.classList.add('nd-open');
  }

  function connLabelClass(c) {
    if (c === 'online') { return 'label-success'; }
    if (c === 'offline') { return 'label-warning'; }
    if (c === 'missing') { return 'label-danger'; }
    return 'label-default';
  }

  function selectNode(id) {
    state.selectedId = id;
    showDetails(id);
  }

  function clearSelection() {
    state.selectedId = null;
    if (state.cy) {
      state.cy.elements().removeClass('path');
      state.cy.elements().unselect();
    }
    var panel = el('nd_details');
    panel.classList.remove('nd-open');
    panel.innerHTML = '<div class="text-muted nd-detail-empty">Click a node for details.</div>';
  }

  /* ---------- controls ---------- */

  function fillSelect(id, values, allLabel, current) {
    var sel = el(id);
    var html = '<option value="">' + esc(allLabel) + '</option>';
    values.forEach(function (v) {
      html += '<option value="' + esc(v) + '"' + (v === current ? ' selected' : '') + '>' + esc(v) + '</option>';
    });
    sel.innerHTML = html;
  }

  function refreshFilterOptions(graph) {
    var cats = {};
    var tags = {};
    graph.nodes.forEach(function (n) {
      if (n.kind !== 'device') { return; }
      cats[n.category || 'Unknown'] = true;
      (n.tags || []).forEach(function (t) { tags[t] = true; });
    });
    state.tagOrder = Object.keys(tags).map(function (t) { return t.toLowerCase(); }).sort();
    fillSelect('nd_filter_category', Object.keys(cats).sort(), 'All categories', state.filters.category);
    fillSelect('nd_filter_tag', Object.keys(tags).sort(), 'All tags', state.filters.tag);
  }

  function renderLegend(graph) {
    var items = [];
    function chip(color, iconKeyName, text) {
      return '<span class="nd-legend-item"><span class="nd-legend-dot" style="background:' + color + '">' +
        '<img src="' + iconUri(iconKeyName) + '" alt=""></span>' + esc(text) + '</span>';
    }
    items.push(chip(ROLE_COLORS.gateway, 'gateway', 'Gateway'));
    items.push(chip(ROLE_COLORS.interface, 'interface', 'Interface / VLAN'));
    items.push(chip(ROLE_COLORS.router, 'router', 'Router hop'));
    items.push(chip(ROLE_COLORS.switch, 'switch', 'Switch'));
    items.push(chip(ROLE_COLORS.ap, 'ap', 'Access point'));
    if (state.colorBy === 'tag') {
      var tags = {};
      graph.nodes.forEach(function (n) { (n.tags || []).forEach(function (t) { tags[t] = true; }); });
      Object.keys(tags).sort().forEach(function (t) { items.push(chip(tagColor(t), 'Other', 'tag: ' + t)); });
      items.push(chip(NO_TAG_COLOR, 'Other', 'untagged'));
    } else {
      ['Computer', 'Mobile', 'Printer', 'Storage', 'Camera', 'Media', 'IoT', 'Other'].forEach(function (c) {
        items.push(chip(CATEGORY_COLORS[c], c, c));
      });
    }
    el('nd_legend').innerHTML = items.join('') +
      '<span class="nd-legend-line"><i style="border-top:3px solid #e67e22"></i> L3 hop</span>' +
      '<span class="nd-legend-line"><i style="border-top:3px dashed #2e9fd6"></i> Wi-Fi</span>' +
      '<span class="nd-legend-line"><i style="border-top:3px solid #c9d1d9"></i> Segment</span>';
  }

  function updateStats(graph) {
    var s = graph.stats || {};
    el('nd_stats').textContent = (s.devices || 0) + ' devices, ' + (s.traced_devices || 0) +
      ' traced, ' + (s.routed_hops || 0) + ' routed hop(s), updated ' + fmtTime(graph.generated_at);
    var limits = el('nd_limits');
    limits.innerHTML = (graph.limits || []).map(function (l) { return '<li>' + esc(l) + '</li>'; }).join('');
  }

  function showMessage(text, cls) {
    var box = el('nd_message');
    if (!text) { box.style.display = 'none'; return; }
    box.className = 'alert ' + (cls || 'alert-info');
    box.textContent = text;
    box.style.display = 'block';
  }

  function loadGraph(forceLayout) {
    return $.ajax({ url: API_GRAPH, type: 'GET', dataType: 'json' }).done(function (graph) {
      if (!graph || !graph.nodes || graph.nodes.length === 0) {
        showMessage((graph && graph.message) || 'No map data yet.', 'alert-warning');
        if (state.cy) { state.cy.elements().remove(); }
        state.signature = '';
        return;
      }
      showMessage('');
      refreshFilterOptions(graph);
      renderLegend(graph);
      updateStats(graph);
      render(graph, forceLayout);
    }).fail(function () {
      showMessage('Could not load map data from the API.', 'alert-danger');
    });
  }

  function bind() {
    el('nd_search').addEventListener('input', function () {
      state.filters.search = this.value.trim();
      if (state.graph) { applyVisibility(state.graph); runLayout(state.graph, false); }
    });
    ['category', 'tag', 'conn'].forEach(function (k) {
      el('nd_filter_' + k).addEventListener('change', function () {
        state.filters[k] = this.value;
        if (state.graph) { applyVisibility(state.graph); runLayout(state.graph, false); }
      });
    });
    el('nd_color_by').addEventListener('change', function () {
      state.colorBy = this.value;
      if (state.graph) { syncElements(state.graph); renderLegend(state.graph); if (state.selectedId) { showDetails(state.selectedId); } }
    });
    el('nd_label_mode').addEventListener('change', function () {
      state.labelMode = this.value;
      if (state.graph) { syncElements(state.graph); }
    });
    el('nd_layout').addEventListener('change', function () {
      state.layout = this.value;
      if (state.graph) { runLayout(state.graph, true); }
    });
    el('nd_btn_fit').addEventListener('click', function () {
      if (state.cy) { state.cy.fit(state.cy.elements().not('.hidden'), 40); }
    });
    el('nd_btn_reload').addEventListener('click', function () { loadGraph(true); });
    el('nd_btn_collect').addEventListener('click', function () {
      var btn = this;
      btn.disabled = true;
      showMessage('Collecting traceroutes and rebuilding the map…', 'alert-info');
      $.ajax({ url: API_REFRESH, type: 'POST', dataType: 'json', timeout: 180000 }).done(function (res) {
        if (res && res.status === 'success') {
          showMessage('Collected ' + (res.traced || 0) + ' trace(s).', 'alert-success');
          setTimeout(function () { showMessage(''); }, 4000);
        } else {
          showMessage((res && res.message) || 'Collection failed.', 'alert-danger');
        }
        loadGraph(false);
      }).fail(function () {
        showMessage('Collection request failed.', 'alert-danger');
      }).always(function () { btn.disabled = false; });
    });
    el('nd_details').addEventListener('click', function (evt) {
      var btn = evt.target.closest ? evt.target.closest('#nd_trace_btn') : null;
      if (!btn) { return; }
      var ip = btn.getAttribute('data-ip');
      var status = el('nd_trace_status');
      btn.disabled = true;
      status.textContent = 'Tracing…';
      $.ajax({
        url: API_TRACE, type: 'POST', dataType: 'json', contentType: 'application/json',
        data: JSON.stringify({ ip: ip }), timeout: 90000
      }).done(function (res) {
        if (res && res.status === 'success') {
          loadGraph(false);
        } else {
          status.textContent = (res && res.message) || 'Trace failed';
          btn.disabled = false;
        }
      }).fail(function () {
        status.textContent = 'Trace request failed';
        btn.disabled = false;
      });
    });
  }

  function init() {
    if (typeof cytoscape === 'undefined') {
      showMessage('Graph library failed to load.', 'alert-danger');
      return;
    }
    bind();
    clearSelection();
    loadGraph(true);
    state.timer = setInterval(function () {
      if (!document.hidden) { loadGraph(false); }
    }, REFRESH_MS);
  }

  window.NetDiscoverMap = {
    radialPositions: radialPositions,
    spanningTree: spanningTree,
    state: state,
    reload: loadGraph
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
