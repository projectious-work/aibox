/*
 * Enhancement of the Releases dropdown (docs-matrix@v1, interfaces.json menu.javascript).
 *
 * Hugo renders the whole dropdown from the release manifest when the page is built, so it works without this script.
 * With JavaScript the script re-renders the list from the live manifest (data-release-manifest) with the same model as
 * `scripts/docs-matrix menu render`, resolves links to the equivalent page of another release, and closes the open menu
 * with Escape. It does nothing visible when the request fails, when the manifest is invalid or when its schemaVersion is
 * not one it knows: the list rendered by Hugo then stays as it is. This script knows schema version 2 only and renders
 * lines[].releases[] only (withdrawn and unlisted entries live in lines[].hidden[] and are never shown).
 *
 * The copies of this file in the immutable archives that are already published are not changed; the manifest keeps the
 * members they read (siteBase, lines[].line, lines[].current.url and .version, lines[].releases[].version and .url).
 */
(function () {
  "use strict";

  var KNOWN_SCHEMA_VERSION = 2;
  var NO_EQUIVALENT = "No equivalent page exists there; opening its home page.";

  var menu = document.querySelector(".release-menu__list[data-release-manifest]");
  if (!menu) return;

  // ---------------------------------------------------------------- keyboard: Escape closes the menu, focus returns to summary
  function enableEscape() {
    var details = menu.closest ? menu.closest("details") : null;
    if (!details || !details.addEventListener) return;
    details.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || !details.open) return;
      details.open = false;
      var summary = details.querySelector ? details.querySelector("summary") : null;
      if (summary && summary.focus) summary.focus();
    });
  }
  enableEscape();

  // ---------------------------------------------------------------- manifest model
  function isString(value) { return typeof value === "string" && value.length > 0; }

  function validate(manifest) {
    if (!manifest || manifest.schemaVersion !== KNOWN_SCHEMA_VERSION || !isString(manifest.siteBase) || !Array.isArray(manifest.lines)) {
      throw new Error("not a manifest this script knows");
    }
    manifest.lines.forEach(function (line) {
      if (!line || !isString(line.line) || (line.role !== "stable" && line.role !== "preview") ||
          !line.current || !isString(line.current.url) || !isString(line.current.label) ||
          !Array.isArray(line.releases) || !Array.isArray(line.hidden)) {
        throw new Error("invalid release line");
      }
      line.releases.concat(line.hidden).forEach(function (release) {
        if (!release || !isString(release.version) || !isString(release.url) || !isString(release.channel) || !isString(release.status)) {
          throw new Error("invalid release entry");
        }
      });
      line.releases.forEach(function (release) {
        if (release.status !== "published") throw new Error("a shown entry is not published");
      });
    });
  }

  function pathOf(url) { return new URL(url, window.location.href).pathname.replace(/\/$/, "") + "/"; }
  function originOf(url) { return new URL(url, window.location.href).origin; }

  // The entry whose base URL contains this page, by the longest path; none when that is a hidden entry or no entry at all.
  function activeUrl(manifest) {
    var candidates = [];
    manifest.lines.forEach(function (line) {
      candidates.push({ url: line.current.url, shown: true });
      line.releases.forEach(function (release) { candidates.push({ url: release.url, shown: true }); });
      line.hidden.forEach(function (release) { candidates.push({ url: release.url, shown: false }); });
    });
    var best = null;
    candidates.forEach(function (candidate) {
      var path = pathOf(candidate.url);
      if (originOf(candidate.url) !== window.location.origin || window.location.pathname.indexOf(path) !== 0) return;
      if (!best || path.length > best.path.length) best = { path: path, shown: candidate.shown, url: candidate.url };
    });
    return best && best.shown ? best : null;
  }

  function accessibleName(line, release, latest) {
    if (!release) {
      if (line.role === "stable") return "Current stable release " + line.line + ", version " + line.current.release;
      return latest ? "Preview line " + line.line + ", latest prerelease " + latest : "Preview line " + line.line + ", no prerelease published";
    }
    var name = release.channel === "stable" ? "Archived release " + release.version
      : release.channel.charAt(0).toUpperCase() + release.channel.slice(1) + " prerelease " + release.version;
    return release.version === latest ? name + ", latest prerelease" : name;
  }

  // ---------------------------------------------------------------- navigation to the equivalent page
  function pagePath(active) {
    if (!active) return "";
    return window.location.pathname.slice(active.path.length);
  }

  function addNavigation(link, item, targetUrl, path) {
    if (!path || !link.addEventListener || typeof fetch !== "function") return;
    var probed = null;
    function probe() {
      if (probed) return probed;
      var candidate = targetUrl.replace(/\/$/, "") + "/" + path;
      probed = fetch(candidate, { method: "HEAD", credentials: "omit" }).then(function (response) {
        return response.ok ? candidate : null;
      }, function () { return null; }).then(function (found) {
        if (found) {
          link.href = found;
        } else if (!item.hint) {
          var hint = document.createElement("span");
          hint.className = "release-menu__hint";
          hint.setAttribute("role", "status");
          hint.textContent = NO_EQUIVALENT;
          item.hint = hint;
          item.appendChild(hint);
        }
        return found;
      });
      return probed;
    }
    link.addEventListener("pointerenter", probe);
    link.addEventListener("focus", probe);
    link.addEventListener("click", function (event) {
      if (probed) return;
      // Not probed yet (touch, or a click without hover): resolve first, then open the page or the home page.
      event.preventDefault();
      probe().then(function (found) { window.location.assign(found || link.href); });
    });
  }

  // ---------------------------------------------------------------- rendering
  function appendItem(fragment, spec, active, path) {
    var li = document.createElement("li");
    var link = document.createElement("a");
    link.href = new URL(spec.href, window.location.href).href;
    link.setAttribute("data-kind", spec.kind);
    link.setAttribute("aria-label", spec.accessibleName);
    if (spec.candidateId) link.setAttribute("data-candidate-id", spec.candidateId);
    if (spec.latest) link.setAttribute("data-latest", "true");
    var isActive = active && pathOf(spec.href) === active.path && originOf(spec.href) === window.location.origin;
    if (isActive) link.setAttribute("aria-current", "page");
    link.textContent = spec.label;
    if (spec.badge) {
      var badge = document.createElement("span");
      badge.className = "release-menu__badge";
      badge.textContent = spec.badge;
      link.appendChild(document.createTextNode(" "));
      link.appendChild(badge);
    }
    li.appendChild(link);
    if (!isActive) addNavigation(link, li, link.href, path);
    fragment.appendChild(li);
  }

  function render(manifest) {
    var fragment = document.createDocumentFragment();
    var active = activeUrl(manifest);
    var path = pagePath(active);
    manifest.lines.forEach(function (line) {
      var headingItem = document.createElement("li");
      headingItem.className = "release-menu__heading";
      var heading = document.createElement("h2");
      heading.textContent = line.line;
      headingItem.appendChild(heading);
      fragment.appendChild(headingItem);
      var latest = line.role === "preview" && line.releases.length ? line.releases[0].version : null;
      appendItem(fragment, { kind: "current", label: line.current.label, href: line.current.url,
        accessibleName: accessibleName(line, null, latest), candidateId: null, latest: false, badge: null }, active, path);
      line.releases.forEach(function (release) {
        appendItem(fragment, { kind: "release", label: release.version, href: release.url,
          accessibleName: accessibleName(line, release, latest),
          candidateId: release.candidate && release.candidate.candidateId ? release.candidate.candidateId : null,
          latest: release.version === latest, badge: release.channel === "stable" ? null : release.channel }, active, path);
      });
    });
    var all = document.createElement("li");
    all.className = "release-menu__all";
    var link = document.createElement("a");
    link.href = new URL(manifest.siteBase + "releases/", window.location.href).href;
    link.setAttribute("data-kind", "all");
    link.textContent = "All releases";
    all.appendChild(link);
    fragment.appendChild(all);
    menu.replaceChildren(fragment);
  }

  fetch(menu.dataset.releaseManifest, { credentials: "omit" })
    .then(function (response) {
      if (!response.ok) throw new Error("release manifest unavailable");
      return response.json();
    })
    .then(function (manifest) {
      validate(manifest);
      render(manifest);
    })
    .catch(function () {
      // Keep the Hugo-rendered list: no visible error for a failed request, an invalid manifest or an unknown schemaVersion.
    });
})();
