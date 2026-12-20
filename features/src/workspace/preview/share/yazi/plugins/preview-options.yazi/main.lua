-- preview-options.yazi: flag files for line numbers and wrapping (v0, unchanged) and the text previewer for text/*
-- (workspace-preview@v2 PV-075, PV-098). A flag is on when its file exists; both are off by default.
local M = {}

local cache_home = os.getenv("XDG_CACHE_HOME") or ((os.getenv("HOME") or "") .. "/.cache")
local state_dir = cache_home .. "/aibox-yazi-preview-options"
local number_flag = state_dir .. "/line-numbers"
local wrap_flag = state_dir .. "/line-wrap"

local function exists(path)
	local f = io.open(path, "r")
	if f then f:close() return true end
	return false
end

-- toggle PATH: removes an existing flag file, otherwise creates it (and its directory). Returns the new state.
local function toggle(path)
	if exists(path) then
		os.remove(path)
		return false
	end
	local f = io.open(path, "w")
	if not f then
		Command("mkdir"):arg({ "-p", state_dir }):spawn()
		f = io.open(path, "w")
	end
	if not f then return nil, "cannot create " .. path end
	f:close()
	return true
end

function M:entry(job)
	job = type(job) == "string" and { args = { job } } or job
	local action = job.args and job.args[1]
	local label, enabled, err
	if action == "toggle-numbers" then
		label = "Line numbers"
		enabled, err = toggle(number_flag)
	elseif action == "toggle-wrap" then
		label = "Line wrapping"
		enabled, err = toggle(wrap_flag)
	else
		return
	end
	if enabled == nil then
		ya.notify({ title = "Preview", content = tostring(err), level = "error", timeout = 5 })
		return
	end
	ya.notify({ title = "Preview", content = label .. (enabled and " on" or " off"), timeout = 2 })
end

function M:peek(job)
	local numbers, wrap = exists(number_flag), exists(wrap_flag)
	local child = Command("bat")
		:arg({ "--theme=ansi", "--color=always", "--paging=never", "--style=" .. (numbers and "numbers" or "plain"),
			"--wrap=never", "--", tostring(job.file.url) })
		:stdout(Command.PIPED):stderr(Command.PIPED):spawn()
	if not child then return require("code"):peek(job) end
	local limit, consumed, lines = job.area.h, 0, {}
	repeat
		local next, event = child:read_line()
		if event == 1 then return require("code"):peek(job) end
		if event ~= 0 then break end
		next = next:gsub("\r?\n$", "")
		consumed = consumed + 1
		if consumed > job.skip then lines[#lines + 1] = next end
	until #lines >= limit
	child:start_kill()
	if job.skip > 0 and consumed < job.skip + limit then
		ya.emit("peek", { math.max(0, consumed - limit), only_if = job.file.url, upper_bound = true })
	else
		ya.preview_widget(job, ui.Text.parse(table.concat(lines, "\n")):area(job.area):wrap(wrap and ui.Wrap.YES or ui.Wrap.NO))
	end
end

function M:seek(job) require("code"):seek(job) end

return M
