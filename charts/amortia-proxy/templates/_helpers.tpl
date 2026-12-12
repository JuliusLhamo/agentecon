{{/*
Expand the name of the chart.
*/}}
{{- define "amortia-proxy.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "amortia-proxy.fullname" -}}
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
{{- define "amortia-proxy.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "amortia-proxy.labels" -}}
helm.sh/chart: {{ include "amortia-proxy.chart" . }}
{{ include "amortia-proxy.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "amortia-proxy.selectorLabels" -}}
app.kubernetes.io/name: {{ include "amortia-proxy.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
ServiceAccount name
*/}}
{{- define "amortia-proxy.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "amortia-proxy.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Resolve effective AMORTIA_TARGET: localhost when upstreamSidecar is enabled, else econ.target
*/}}
{{- define "amortia-proxy.targetUrl" -}}
{{- if .Values.upstreamSidecar.enabled }}
{{- printf "http://127.0.0.1:%v" .Values.upstreamSidecar.port }}
{{- else }}
{{- .Values.econ.target }}
{{- end }}
{{- end }}

{{/*
Resolve Secret name for AMORTIA_PROVIDER_KEY (empty if neither existingSecret nor providerKey is set)
*/}}
{{- define "amortia-proxy.secretName" -}}
{{- if .Values.secret.existingSecret }}
{{- .Values.secret.existingSecret }}
{{- else if .Values.secret.providerKey }}
{{- printf "%s-secret" (include "amortia-proxy.fullname" .) }}
{{- end }}
{{- end }}
