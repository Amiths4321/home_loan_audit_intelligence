#!/bin/sh
# One-shot ELK bootstrap: kibana_system password, retention (ILM), index template,
# least-privilege writer role/user, Kibana data view, saved searches and alert rules.
# Idempotent. Secrets come from the environment and are never printed.
set -eu
ES=http://elasticsearch:9200
KB=http://kibana:5601
: "${ELASTIC_PASSWORD:?ELASTIC_PASSWORD is required}"
: "${KIBANA_PASSWORD:?KIBANA_PASSWORD is required}"
: "${LOGSTASH_WRITER_PASSWORD:?LOGSTASH_WRITER_PASSWORD is required}"
RETENTION_DAYS="${LOG_RETENTION_DAYS:-90}"
A="-s -u elastic:${ELASTIC_PASSWORD} -H Content-Type:application/json"
K="-s -u elastic:${ELASTIC_PASSWORD} -H Content-Type:application/json -H kbn-xsrf:heronidp"

until curl $A -o /dev/null -f "$ES/_cluster/health?wait_for_status=yellow&timeout=5s"; do sleep 3; done

put() { # method url body
  code=$(curl $A -o /dev/null -w '%{http_code}' -X "$1" "$2" -d "$3")
  case "$code" in 2*) echo "ok   $1 $2";; *) echo "FAIL $1 $2 -> $code"; exit 1;; esac
}

put POST "$ES/_security/user/kibana_system/_password" "{\"password\":\"${KIBANA_PASSWORD}\"}"
put PUT "$ES/_ilm/policy/heronidp-logs" "{\"policy\":{\"phases\":{\"hot\":{\"actions\":{}},\"delete\":{\"min_age\":\"${RETENTION_DAYS}d\",\"actions\":{\"delete\":{}}}}}}"
put PUT "$ES/_index_template/heronidp-logs" '{"index_patterns":["heronidp-logs-*"],"template":{"settings":{"number_of_replicas":0,"index.lifecycle.name":"heronidp-logs"},"mappings":{"properties":{"@timestamp":{"type":"date"},"level":{"type":"keyword"},"service":{"type":"keyword"},"environment":{"type":"keyword"},"logger":{"type":"keyword"},"request_id":{"type":"keyword"},"outcome":{"type":"keyword"},"operation":{"type":"keyword"},"event":{"type":"keyword"},"status_code":{"type":"integer"},"duration_ms":{"type":"float"},"message":{"type":"text"}}}}}'
put PUT "$ES/_security/role/heron_log_writer" '{"cluster":["monitor"],"indices":[{"names":["heronidp-logs-*"],"privileges":["create_index","create","index","write"]}]}'
put PUT "$ES/_security/user/heron_logstash" "{\"password\":\"${LOGSTASH_WRITER_PASSWORD}\",\"roles\":[\"heron_log_writer\"]}"

until curl $K -o /dev/null -f "$KB/api/status"; do sleep 5; done
DV=$(curl $K -X POST "$KB/api/data_views/data_view" -d '{"override":true,"data_view":{"id":"heronidp-logs","title":"heronidp-logs-*","name":"HeronIDP logs","timeFieldName":"@timestamp"}}' -o /dev/null -w '%{http_code}')
echo "data view -> $DV"

# Log-only connector so fired alerts are visible; operators add e-mail / chat / paging connectors.
# Connector ids with encrypted attributes must be UUIDs; 409 = already exists.
CONNECTOR_ID=7d1f3a52-8c4e-4b0a-9e6d-2f5a1c0b9e41
code=$(curl $K -o /dev/null -w '%{http_code}' -X POST "$KB/api/actions/connector/$CONNECTOR_ID" -d '{"name":"HeronIDP alert log","connector_type_id":".server-log"}')
case "$code" in 2*|409) echo "connector -> $code";; *) echo "FAIL connector -> $code"; exit 1;; esac

rule() { # id name window_min threshold comparator query-json
  body="{\"name\":\"$2\",\"rule_type_id\":\".es-query\",\"consumer\":\"alerts\",\"schedule\":{\"interval\":\"1m\"},\"params\":{\"searchType\":\"esQuery\",\"index\":[\"heronidp-logs-*\"],\"timeField\":\"@timestamp\",\"esQuery\":\"$6\",\"size\":10,\"threshold\":[$4],\"thresholdComparator\":\"$5\",\"timeWindowSize\":$3,\"timeWindowUnit\":\"m\",\"excludeHitsFromPreviousRun\":false},\"actions\":[{\"group\":\"query matched\",\"frequency\":{\"summary\":false,\"notify_when\":\"onActionGroupChange\",\"throttle\":null},\"id\":\"${CONNECTOR_ID}\",\"params\":{\"level\":\"warn\",\"message\":\"$2: {{context.hits.length}} matching log records in the last $3 minutes\"}}]}"
  code=$(curl $K -o /dev/null -w '%{http_code}' -X POST "$KB/api/alerting/rule/$1" -d "$body")
  case "$code" in 2*|409) echo "rule $1 -> $code";; *) echo "FAIL rule $1 -> $code"; exit 1;; esac
}
# Rule ids are fixed UUIDs (required for rules with encrypted attributes; keeps re-runs idempotent).
# Q: query_string bodies, quotes escaped for embedding in JSON
rule a1c6e0d2-3b57-4f10-8a21-6d0e9b7c1001  "HeronIDP: >=20 authentication/authorisation failures in 60 min" 60 20 ">=" '{\"query\":{\"query_string\":{\"query\":\"service:api AND (status_code:401 OR status_code:403)\"}}}'
rule a1c6e0d2-3b57-4f10-8a21-6d0e9b7c1002     "HeronIDP: API 5xx or exception in 5 min" 5 1 ">=" '{\"query\":{\"query_string\":{\"query\":\"service:api AND (status_code:>=500 OR outcome:exception)\"}}}'
rule a1c6e0d2-3b57-4f10-8a21-6d0e9b7c1003  "HeronIDP: worker ERROR logs in 15 min" 15 1 ">=" '{\"query\":{\"query_string\":{\"query\":\"service:worker AND level:(ERROR OR CRITICAL)\"}}}'
rule a1c6e0d2-3b57-4f10-8a21-6d0e9b7c1004        "HeronIDP: malware detected or scanner unavailable in 5 min" 5 1 ">=" '{\"query\":{\"query_string\":{\"query\":\"event:(malware_rejected OR malware_scan_unavailable)\"}}}'
rule a1c6e0d2-3b57-4f10-8a21-6d0e9b7c1005     "HeronIDP: no API log records in 10 min" 10 1 "<" '{\"query\":{\"query_string\":{\"query\":\"service:api\"}}}'

search() { # id title kql
  curl $K -o /dev/null -X POST "$KB/api/saved_objects/search/$1?overwrite=true" -d "{\"attributes\":{\"title\":\"$2\",\"columns\":[\"service\",\"level\",\"message\",\"status_code\",\"request_id\"],\"sort\":[[\"@timestamp\",\"desc\"]],\"kibanaSavedObjectMeta\":{\"searchSourceJSON\":\"{\\\"query\\\":{\\\"language\\\":\\\"kuery\\\",\\\"query\\\":\\\"$3\\\"},\\\"filter\\\":[],\\\"indexRefName\\\":\\\"kibanaSavedObjectMeta.searchSourceJSON.index\\\"}\"}},\"references\":[{\"id\":\"heronidp-logs\",\"name\":\"kibanaSavedObjectMeta.searchSourceJSON.index\",\"type\":\"index-pattern\"}]}"
  echo "search $1 done"
}
search heron-s-errors "HeronIDP - errors" "level:ERROR or level:CRITICAL or outcome:exception"
search heron-s-auth "HeronIDP - auth failures" "status_code:401 or status_code:403"
search heron-s-malware "HeronIDP - malware and scanner" "event:malware_rejected or event:malware_scan_unavailable"
search heron-s-requests "HeronIDP - API requests" "service:api and operation:*"
echo "ELK setup complete (retention ${RETENTION_DAYS} days)"
