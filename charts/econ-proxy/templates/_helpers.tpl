{{/*
Expand the name of the chart.
*/}}
{{- define "econ-proxy.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "econ-proxy.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "econ-proxy.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "econ-proxy.labels" -}}
helm.sh/chart: {{ include "econ-proxy.chart" . }}
{{ include "econ-proxy.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "econ-proxy.selectorLabels" -}}
app.kubernetes.io/name: {{ include "econ-proxy.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
ServiceAccount name
*/}}
{{- define "econ-proxy.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "econ-proxy.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Resolve effective ECON_TARGET: localhost when upstreamSidecar is enabled, else econ.target
*/}}
{{- define "econ-proxy.targetUrl" -}}
{{- if .Values.upstreamSidecar.enabled }}
{{- printf "http://127.0.0.1:%v" .Values.upstreamSidecar.port }}
{{- else }}
{{- .Values.econ.target }}
{{- end }}
{{- end }}

{{/*
Resolve Secret name for ECON_PROVIDER_KEY (empty if neither existingSecret nor providerKey is set)
*/}}
{{- define "econ-proxy.secretName" -}}
{{- if .Values.secret.existingSecret }}
{{- .Values.secret.existingSecret }}
{{- else if .Values.secret.providerKey }}
{{- printf "%s-secret" (include "econ-proxy.fullname" .) }}
{{- end }}
{{- end }}
