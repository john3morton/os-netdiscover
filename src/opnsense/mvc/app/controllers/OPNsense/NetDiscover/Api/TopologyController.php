<?php
namespace OPNsense\NetDiscover\Api;

use OPNsense\Base\ApiControllerBase;

/**
 * Network map API (v2.2.0).
 *   GET  /api/netdiscover/topology/graph    derived node/edge graph
 *   POST /api/netdiscover/topology/trace    {"ip": "10.0.0.5"} trace one known device now
 *   POST /api/netdiscover/topology/refresh  run a collection cycle + rebuild graph
 */
class TopologyController extends ApiControllerBase
{
    private const SCRIPT = "/usr/local/opnsense/scripts/NetDiscover/topology.py";
    private const GRAPH_FILE = "/var/db/netdiscover/topology_graph.json";

    private function emptyGraph($message)
    {
        return [
            "status" => "empty",
            "message" => $message,
            "generated_at" => 0,
            "gateway_id" => "gateway",
            "nodes" => [],
            "edges" => [],
            "stats" => ["nodes" => 0, "edges" => 0, "devices" => 0, "traced_devices" => 0],
            "limits" => []
        ];
    }

    private function runScript(array $args)
    {
        if (!file_exists(self::SCRIPT)) {
            return ["status" => "error", "message" => "topology.py not found"];
        }
        $cmd = "python3 " . escapeshellarg(self::SCRIPT);
        foreach ($args as $arg) {
            $cmd .= " " . escapeshellarg($arg);
        }
        $output = [];
        $code = 0;
        exec($cmd . " 2>&1", $output, $code);
        $decoded = json_decode(implode("\n", $output), true);
        if (!is_array($decoded)) {
            return ["status" => "error", "message" => "Unexpected topology output", "output" => implode("\n", $output)];
        }
        return $decoded;
    }

    public function graphAction()
    {
        if (!file_exists(self::GRAPH_FILE)) {
            return $this->emptyGraph("No map data yet. Enable NetDiscover and wait for a scan, or click Refresh.");
        }
        $raw = @file_get_contents(self::GRAPH_FILE);
        $graph = json_decode($raw === false ? '' : $raw, true);
        if (!is_array($graph) || !isset($graph['nodes'])) {
            return $this->emptyGraph("Map data is unreadable. Click Refresh to rebuild it.");
        }
        $graph['status'] = 'ok';
        return $graph;
    }

    public function traceAction()
    {
        if (!$this->request->isPost()) {
            return ["status" => "error", "message" => "POST required"];
        }
        $payload = $this->request->getJsonRawBody(true);
        if (!is_array($payload)) {
            $payload = $this->request->getPost();
        }
        $ip = isset($payload['ip']) ? trim($payload['ip']) : '';
        if ($ip === '' || !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) {
            return ["status" => "error", "message" => "Valid IPv4 address required"];
        }
        return $this->runScript(["trace", $ip]);
    }

    public function refreshAction()
    {
        if (!$this->request->isPost()) {
            return ["status" => "error", "message" => "POST required"];
        }
        return $this->runScript(["collect"]);
    }
}
