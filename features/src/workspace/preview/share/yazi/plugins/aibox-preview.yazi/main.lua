-- aibox-preview.yazi: the one previewer of every helper-routed format (workspace-preview@v3 PV-032, PV-040,
-- PV-041, PV-061). peek calls `aibox-preview render FILE --width W --height H --page P --format json` as an
-- argument vector (no shell, no string composition) and shows the text, the card or the image. A non-zero exit,
-- unparseable output, a crash or a timeout of the helper shows the one-line card `preview failed`.
local M = {}

-- A small JSON reader: the only members read are status, output.kind, output.text and output.path.
local function decode(s)
	local pos = 1
	local function ws() pos = s:find("%S", pos) or #s + 1 end
	local value
	local function str()
		local out, i = {}, pos + 1
		while i <= #s do
			local c = s:sub(i, i)
			if c == '"' then pos = i + 1; return table.concat(out) end
			if c == "\\" then
				local n = s:sub(i + 1, i + 1)
				if n == "u" then
					local code = tonumber(s:sub(i + 2, i + 5), 16)
					if not code then error("bad escape") end
					i = i + 6
					if code >= 0xD800 and code <= 0xDBFF and s:sub(i, i + 1) == "\\u" then
						local low = tonumber(s:sub(i + 2, i + 5), 16)
						if low then code = 0x10000 + (code - 0xD800) * 0x400 + (low - 0xDC00); i = i + 6 end
					end
					out[#out + 1] = utf8.char(code)
				else
					local map = { n = "\n", t = "\t", r = "\r", b = "\b", f = "\f", ["/"] = "/", ["\\"] = "\\", ['"'] = '"' }
					out[#out + 1] = map[n] or error("bad escape")
					i = i + 2
				end
			else
				out[#out + 1] = c
				i = i + 1
			end
		end
		error("unterminated string")
	end
	function value()
		ws()
		local c = s:sub(pos, pos)
		if c == "{" then
			local t = {}
			pos = pos + 1; ws()
			if s:sub(pos, pos) == "}" then pos = pos + 1; return t end
			while true do
				ws()
				local k = str(); ws()
				if s:sub(pos, pos) ~= ":" then error("expected colon") end
				pos = pos + 1
				t[k] = value(); ws()
				local d = s:sub(pos, pos); pos = pos + 1
				if d == "}" then return t end
				if d ~= "," then error("expected comma") end
			end
		elseif c == "[" then
			local t = {}
			pos = pos + 1; ws()
			if s:sub(pos, pos) == "]" then pos = pos + 1; return t end
			while true do
				t[#t + 1] = value(); ws()
				local d = s:sub(pos, pos); pos = pos + 1
				if d == "]" then return t end
				if d ~= "," then error("expected comma") end
			end
		elseif c == '"' then
			return str()
		else
			local lit = s:match("^[%w%.%+%-]+", pos)
			if not lit then error("bad value") end
			pos = pos + #lit
			if lit == "true" then return true elseif lit == "false" then return false elseif lit == "null" then return nil end
			return tonumber(lit) or error("bad literal")
		end
	end
	local v = value()
	ws()
	if pos <= #s then error("trailing data") end
	return v
end

local function show(job, widget)
	if widget.area then widget = widget:area(job.area) end
	ya.preview_widget(job, { widget })
end

local function card(job, text)
	show(job, ui.Text(text or "preview failed"))
end

function M:peek(job)
	local url = tostring(job.file.url)
	local skip = job.skip or 0
	local page = 1
	if url:lower():match("%.pdf$") then page = skip + 1 end
	local child = Command("aibox-preview")
		:arg({ "render", url, "--width", tostring(job.area.w), "--height", tostring(job.area.h),
			"--page", tostring(page), "--format", "json" })
		:stdout(Command.PIPED):stderr(Command.NULL):spawn()
	if not child then return card(job) end
	local out = child:wait_with_output()
	if not out or not out.status or not out.status.success then return card(job) end
	local ok, doc = pcall(decode, out.stdout)
	if not ok or type(doc) ~= "table" or type(doc.output) ~= "table" then return card(job) end
	local o = doc.output
	if o.kind == "image" and o.path then
		-- an image is shown by Yazi's own image adapter. Yazi 26.9.1 (the pin) offers ya.image_show(url, area), which returns the
		-- shown rectangle and an error; its own previewers hand that error to ya.preview_widget. `Image.show` is the name that
		-- the stub of the specification models (SD-5: real Yazi has no such global), kept as the second choice.
		if ya.image_show then
			local _, err = ya.image_show(Url(o.path), job.area)
			ya.preview_widget(job, err)
			return
		end
		if Image and Image.show then
			Image.show(Url(o.path), job.area)
			return
		end
		return card(job)
	end
	if type(o.text) ~= "string" then return card(job) end
	if o.kind == "card" then return card(job, o.text) end
	local lines, n = {}, 0
	local wrapped = false
	for line in (o.text .. "\n"):gmatch("(.-)\n") do
		n = n + 1
		if n > skip and #lines < job.area.h then lines[#lines + 1] = line end
	end
	if page > 1 then lines = {}; for line in (o.text .. "\n"):gmatch("(.-)\n") do lines[#lines + 1] = line end end
	local widget = ui.Text.parse(table.concat(lines, "\n"))
	if widget.wrap and ui.Wrap then widget = widget:wrap(ui.Wrap.NO) end
	show(job, widget)
end

function M:seek(job)
	local h = cx.active.preview
	ya.emit("peek", { math.max(0, h.skip + job.units), only_if = job.file.url })
end

return M
