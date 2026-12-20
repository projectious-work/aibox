local M = {}

local function shell_quote(value)
	return "'" .. tostring(value):gsub("'", "'\\''") .. "'"
end

local function preview_command(job, command)
	local child = Command("sh")
		:arg({ "-lc", command })
		:stdout(Command.PIPED)
		:stderr(Command.PIPED)
		:spawn()

	if not child then
		return require("code"):peek(job)
	end

	local limit = job.area.h
	local i, lines = 0, ""
	repeat
		local next, event = child:read_line()
		if event == 1 then
			return require("code"):peek(job)
		elseif event ~= 0 then
			break
		end

		i = i + 1
		if i > job.skip then
			lines = lines .. next
		end
	until i >= job.skip + limit

	child:start_kill()
	if job.skip > 0 and i < job.skip + limit then
		ya.emit("peek", { math.max(0, i - limit), only_if = job.file.url, upper_bound = true })
	else
		lines = lines:gsub("	", string.rep(" ", rt.preview.tab_size))
		ya.preview_widget(
			job,
			ui.Text.parse(lines):area(job.area):wrap(rt.preview.wrap == "yes" and ui.Wrap.YES or ui.Wrap.NO)
		)
	end
end

function M:peek(job)
	local file = shell_quote(job.file.url)
	local sql = [[
SELECT 'SQLite database: ' || sqlite_version() AS summary;
SELECT '';
SELECT type, name, tbl_name AS owner
  FROM sqlite_schema
 WHERE type IN ('table', 'view', 'index', 'trigger')
 ORDER BY type, name
 LIMIT 120;
SELECT '';
SELECT m.name AS table_name, p.cid, p.name AS column_name, p.type, p.pk
  FROM sqlite_schema AS m
  JOIN pragma_table_info(m.name) AS p
 WHERE m.type IN ('table', 'view')
 ORDER BY m.name, p.cid
 LIMIT 240;
]]
	local command = table.concat({
		"if ! command -v sqlite3 >/dev/null 2>&1; then",
		"  echo 'SQLite preview requires: aibox set addon data-preview enabled --apply'; exit 0;",
		"fi;",
		-- The database is untrusted: read-only, the schema is not trusted (a view,
		-- trigger, CHECK or default cannot call unsafe functions), extension
		-- loading is off, defensive mode on, -safe disables the unsafe dot-commands
		-- and functions, and -init /dev/null skips ~/.sqliterc (which may run any
		-- dot-command).
		"sqlite3 -init /dev/null -safe -readonly -cmd 'PRAGMA trusted_schema=OFF' -cmd '.dbconfig load_extension off' -cmd '.dbconfig defensive on'"
			.. " -cmd '.mode box' -cmd '.headers on' " .. file .. " " .. shell_quote(sql)
			.. " 2>&1",
	}, " ")
	preview_command(job, command)
end

function M:seek(job)
	require("code"):seek(job)
end

return M
