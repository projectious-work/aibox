package pdfserver

import (
	"html"
	"strings"
)

// The viewer assets are embedded; each is at most 4096 bytes (previewSite.server.routes).
const viewerJS = `"use strict";
(function () {
  var f = document.getElementById("pdf");
  var s = document.getElementById("state");
  if (!f || !window.EventSource) { return; }
  var name = document.body.getAttribute("data-name");
  var es = new EventSource("/documents/" + encodeURIComponent(name) + "/events");
  es.addEventListener("revision", function (e) {
    f.src = "/documents/" + encodeURIComponent(name) + "/document.pdf?rev=" + encodeURIComponent(e.data);
    if (s) { s.textContent = "updated"; }
  });
  es.addEventListener("stopping", function () { es.close(); if (s) { s.textContent = "preview stopped"; } });
  es.onerror = function () { if (s) { s.textContent = "reconnecting"; } };
  es.onopen = function () { if (s) { s.textContent = "live"; } };
})();
`

const viewerCSS = `html, body { margin: 0; height: 100%; font: 14px system-ui, sans-serif; color-scheme: light dark; }
body { display: flex; flex-direction: column; }
header { padding: 4px 10px; display: flex; gap: 12px; align-items: baseline; border-bottom: 1px solid #8884; }
header a { color: inherit; }
iframe { flex: 1; border: 0; width: 100%; }
ul { line-height: 1.8; }
`

func page(title, body, attrs string) string {
	return "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">" +
		"<title>" + html.EscapeString(title) + "</title><link rel=\"stylesheet\" href=\"/assets/viewer.css\"></head>" +
		"<body" + attrs + ">" + body + "<script src=\"/assets/viewer.js\"></script></body></html>\n"
}

// ViewerPage is the page of one document.
func ViewerPage(name string, many bool) string {
	n := html.EscapeString(name)
	back := ""
	if many {
		back = "<a href=\"/\">all documents</a>"
	}
	return page(name, "<header>"+back+"<strong>"+n+"</strong><span id=\"state\"></span></header><iframe id=\"pdf\" title=\""+n+"\" src=\"/documents/"+n+"/document.pdf\"></iframe>", " data-name=\""+n+"\"")
}

// IndexPage lists the documents.
func IndexPage(names []string) string {
	var b strings.Builder
	b.WriteString("<header><strong>Documents</strong></header>")
	if len(names) == 0 {
		b.WriteString("<p>No document is listed yet. Run <code>aibox-tex build</code>.</p>")
	} else {
		b.WriteString("<ul>")
		for _, n := range names {
			e := html.EscapeString(n)
			b.WriteString("<li><a href=\"/documents/" + e + "/\">" + e + "</a></li>")
		}
		b.WriteString("</ul>")
	}
	return page("Documents", b.String(), "")
}
