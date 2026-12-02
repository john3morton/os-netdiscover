<style>
  .nd-map-wrap { display:flex; gap:12px; align-items:stretch; }
  #nd_map { flex:1 1 auto; min-height:560px; height:68vh; border:1px solid #d5dbe1; border-radius:4px; background:#fafbfc; }
  #nd_details { flex:0 0 320px; max-width:320px; max-height:68vh; overflow:auto; border:1px solid #d5dbe1; border-radius:4px; padding:10px; background:#fff; }
  .nd-detail-title { font-size:16px; font-weight:bold; word-break:break-all; }
  .nd-detail-head { padding-left:8px; margin-bottom:8px; }
  .nd-detail-table th { width:34%; color:#666; font-weight:normal; }
  .nd-detail-table td { word-break:break-all; }
  .nd-detail-path, .nd-detail-trace { margin:8px 0; font-size:90%; }
  .nd-toolbar { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:10px; }
  .nd-toolbar select, .nd-toolbar input { height:30px; }
  #nd_legend { margin-top:8px; display:flex; flex-wrap:wrap; gap:10px; font-size:90%; align-items:center; }
  .nd-legend-item { display:inline-flex; align-items:center; gap:4px; }
  .nd-legend-dot { display:inline-flex; width:20px; height:20px; border-radius:50%; align-items:center; justify-content:center; }
  .nd-legend-dot img { width:12px; height:12px; }
  .nd-legend-line i { display:inline-block; width:22px; vertical-align:middle; margin-right:4px; }
  @media (max-width: 991px) { .nd-map-wrap { flex-direction:column; } #nd_details { flex-basis:auto; max-width:none; } }
</style>

<div class="content-box" style="padding:12px 16px;">
  <div class="pull-right">
    <span class="label label-default" style="margin-right:8px;">v2.2.0</span>
    <a class="btn btn-xs btn-default" href="/ui/netdiscover/"><i class="fa fa-list"></i> Inventory</a>
  </div>
  <h1>Network Map</h1>
  <p class="text-muted">
    Topology built from discovered devices, interfaces and stored traceroute hop chains. Gateway at the center.
    <span id="nd_stats"></span>
  </p>

  <div id="nd_message" class="alert alert-info" style="display:none" role="alert"></div>

  <div class="nd-toolbar">
    <div class="input-group input-group-sm" style="width:240px;">
      <span class="input-group-addon"><i class="fa fa-search"></i></span>
      <input type="text" class="form-control" id="nd_search" placeholder="Search IP, MAC, name, vendor, tag...">
    </div>
    <select class="form-control input-sm" id="nd_filter_category" style="width:auto"><option value="">All categories</option></select>
    <select class="form-control input-sm" id="nd_filter_tag" style="width:auto"><option value="">All tags</option></select>
    <select class="form-control input-sm" id="nd_filter_conn" style="width:auto">
      <option value="active">Hide gone</option>
      <option value="">All states</option>
      <option value="online">Online</option>
      <option value="offline">Offline / missing</option>
      <option value="gone">Gone</option>
    </select>
    <select class="form-control input-sm" id="nd_color_by" style="width:auto" title="Color nodes by">
      <option value="type">Color: type</option>
      <option value="tag">Color: tag</option>
    </select>
    <select class="form-control input-sm" id="nd_label_mode" style="width:auto" title="Node labels">
      <option value="name">Label: name</option>
      <option value="ip">Label: IP</option>
      <option value="both">Label: both</option>
    </select>
    <select class="form-control input-sm" id="nd_layout" style="width:auto" title="Layout">
      <option value="radial">Layout: radial</option>
      <option value="tree">Layout: tree</option>
      <option value="force">Layout: force</option>
    </select>
    <button class="btn btn-xs btn-default" id="nd_btn_fit" title="Fit to screen"><i class="fa fa-arrows-alt"></i></button>
    <button class="btn btn-xs btn-default" id="nd_btn_reload" title="Reload map"><i class="fa fa-refresh"></i></button>
    <button class="btn btn-xs btn-primary" id="nd_btn_collect" title="Run traceroute collection now"><i class="fa fa-random"></i> Collect traces</button>
    <span class="text-muted" id="nd_visible_count"></span>
  </div>

  <div class="nd-map-wrap">
    <div id="nd_map"></div>
    <div id="nd_details"></div>
  </div>

  <div id="nd_legend"></div>

  <details style="margin-top:10px;">
    <summary class="text-muted">Limits</summary>
    <ul id="nd_limits" class="text-muted"></ul>
  </details>
</div>

<script src="{{ cache_safe('/ui/js/netdiscover/vendor/cytoscape.min.js') }}"></script>
<script src="{{ cache_safe('/ui/js/netdiscover/map.js') }}"></script>
