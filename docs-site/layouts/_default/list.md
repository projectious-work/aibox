# {{ .Title }}
{{ with .Description }}
> {{ . }}
{{ end }}
{{ partial "docs-matrix-md.html" (dict "text" .RawContent "raw" .RawContent) }}
{{ range .Pages.ByWeight }}
- [{{ .LinkTitle }}]({{ .Permalink }}){{ with .Description }} — {{ . }}{{ end }}
{{- end }}
