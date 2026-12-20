-- usage: lua5.4 run.lua <assets-yazi-dir> <plugin> <cases.json-as-lua-table-file> <case id>
-- Loads <assets-yazi-dir>/plugins/<plugin>.yazi/main.lua with the stub globals only, runs its entry or peek,
-- and prints one line per recorded call as `name<TAB>arg1<TAB>arg2`. The cases file is a Lua table literal produced by the test track from cases.json.
local dir, plugin, casesfile, id = arg[1], arg[2], arg[3], arg[4]
local stub = dofile(arg[0]:gsub("run.lua$", "yazi-stub.lua"))
local cases = dofile(casesfile)
local case = cases[id]
stub.begin(case)
local env = setmetatable({}, { __index = function(_, k)
  local v = stub.globals[k] or _G[k]
  if v == nil then error("undefined global " .. k .. " (not part of the stub)") end
  return v end })
local chunk = assert(loadfile(dir .. "/plugins/" .. plugin .. ".yazi/main.lua", "t", env))
local P = chunk()
local fn = case.entry == "peek" and P.peek or P.entry
fn(P, case.job)
for _, c in ipairs(stub.calls()) do print(c.name .. "\t" .. table.concat(c.args, "\t")) end
