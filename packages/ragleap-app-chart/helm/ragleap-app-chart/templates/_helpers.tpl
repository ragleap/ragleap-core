{{/*
Resource name for a given service entry.
*/}}
{{- define "ragleap-app-chart.serviceName" -}}
{{- printf "%s-%s" .Release.Name .service.name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Common labels for a given service entry.
*/}}
{{- define "ragleap-app-chart.serviceLabels" -}}
app: {{ .service.name }}
release: {{ .Release.Name }}
managed-by: ragleap-app-chart
{{- end -}}

{{/*
Resolve resources block: per-service override, else chart-level default.
*/}}
{{- define "ragleap-app-chart.resources" -}}
{{- if .service.resources -}}
{{ toYaml .service.resources }}
{{- else -}}
{{ toYaml .Values.defaultResources }}
{{- end -}}
{{- end -}}

{{/*
Resolve securityContext block: per-service override, else chart-level default.
*/}}
{{- define "ragleap-app-chart.securityContext" -}}
{{- if .service.securityContext -}}
{{ toYaml .service.securityContext }}
{{- else -}}
{{ toYaml .Values.defaultSecurityContext }}
{{- end -}}
{{- end -}}

{{/*
Fail before emitting resources when cross-service settings cannot be rendered
safely. Shape and scalar bounds are validated by values.schema.json.
*/}}
{{- define "ragleap-app-chart.validateServices" -}}
{{- $names := dict -}}
{{- $resourceNames := dict -}}
{{- range $index, $svc := .Values.services -}}
  {{- $name := $svc.name -}}
  {{- if hasKey $names $name -}}
    {{- fail (printf "services[%d].name duplicates service %q" $index $name) -}}
  {{- end -}}
  {{- $_ := set $names $name true -}}
  {{- $resourceName := include "ragleap-app-chart.serviceName" (dict "Release" $.Release "service" $svc) -}}
  {{- if hasKey $resourceNames $resourceName -}}
    {{- fail (printf "services[%d].name %q generates the same Kubernetes resource name as service %q after truncation" $index $name (get $resourceNames $resourceName)) -}}
  {{- end -}}
  {{- $_ := set $resourceNames $resourceName $name -}}

  {{- $autoscaling := $svc.autoscaling | default dict -}}
  {{- if $autoscaling.enabled -}}
    {{- if $svc.persistent -}}
      {{- fail (printf "services[%d] %q cannot enable autoscaling while using a persistent ReadWriteOnce volume" $index $name) -}}
    {{- end -}}
    {{- $minReplicas := int ($autoscaling.minReplicas | default 1) -}}
    {{- $maxReplicas := int $autoscaling.maxReplicas -}}
    {{- if gt $minReplicas $maxReplicas -}}
      {{- fail (printf "services[%d] %q autoscaling.minReplicas must not exceed autoscaling.maxReplicas" $index $name) -}}
    {{- end -}}
    {{- $targetCPU := int ($autoscaling.targetCPUUtilizationPercentage | default 80) -}}
    {{- if or (lt $targetCPU 1) (gt $targetCPU 100) -}}
      {{- fail (printf "services[%d] %q autoscaling.targetCPUUtilizationPercentage must be between 1 and 100" $index $name) -}}
    {{- end -}}
    {{- $resources := $svc.resources | default $.Values.defaultResources | default dict -}}
    {{- $requests := get $resources "requests" | default dict -}}
    {{- $cpuRequest := get $requests "cpu" -}}
    {{- if or (not (hasKey $requests "cpu")) (eq (printf "%v" $cpuRequest) "") -}}
      {{- fail (printf "services[%d] %q enables CPU autoscaling but has no CPU request in resources.requests or defaultResources.requests" $index $name) -}}
    {{- end -}}
  {{- end -}}
{{- end -}}

{{- range $index, $svc := .Values.services -}}
  {{- range $dependency := $svc.dependsOn -}}
    {{- if not (hasKey $names $dependency) -}}
      {{- fail (printf "services[%d] %q dependsOn unknown service %q" $index $svc.name $dependency) -}}
    {{- end -}}
    {{- if eq $dependency $svc.name -}}
      {{- fail (printf "services[%d] %q cannot depend on itself" $index $svc.name) -}}
    {{- end -}}
  {{- end -}}
{{- end -}}
{{- end -}}
