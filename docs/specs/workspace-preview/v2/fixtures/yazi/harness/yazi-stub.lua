-- workspace-preview@v2: stub of the Yazi API used by the plugins of yazi.plugins.
-- It defines exactly these names; any other global access fails the case. Stub of the API at the pin (premise U3).
local calls = {}
local function rec(name, ...) calls[#calls + 1] = { name = name, args = { ... } } end
local case = nil

local Stub = {}
function Stub.begin(c) case = c; calls = {} end
function Stub.calls() return calls end

local Command = {}
Command.__index = Command
setmetatable(Command, { __call = function(_, program)
  local self = setmetatable({ program = program, argv = {}, envs = {} }, Command)
  return self
end })
Command.NULL = "null"; Command.PIPED = "piped"
function Command:arg(a) if type(a) == "table" then for _, v in ipairs(a) do self.argv[#self.argv + 1] = v end else self.argv[#self.argv + 1] = a end return self end
function Command:env(k, v) self.envs[k] = v return self end
function Command:stdin(_) return self end
function Command:stdout(_) return self end
function Command:stderr(_) return self end
function Command:spawn()
  rec("spawn", self.program, table.unpack(self.argv))
  if case.helper.crash then return nil, "crash" end
  return self
end
function Command:wait_with_output()
  if case.helper.timeout then return nil, "timeout" end
  return { status = { code = case.helper.exit, success = case.helper.exit == 0 }, stdout = case.helper.stdout or "", stderr = "" }
end

local ui = { Text = setmetatable({}, { __call = function(_, s) rec("ui.Text", s) return { text = s } end }) }
function ui.Text.parse(s) rec("ui.Text.parse", s) return { text = s, parsed = true } end
function ui.Text.area(_, _) return { area = true } end
ui.Wrap = { YES = "yes", NO = "no" }

local ya = {}
function ya.preview_widget(job, widgets) rec("ya.preview_widget", #widgets) end
function ya.notify(t) rec("ya.notify", t.title or t.content) end
function ya.sync(f) return f end
function ya.emit(name, args) rec("ya.emit", name) end

local Image = {}
function Image.show(url, area) rec("Image.show", tostring(url)) end

local fs = { cha = function(_) return { is_dir = false, len = 1 } end }
local cx = { active = { preview = { skip = case and case.skip or 0 } } }
local th = { git = {} }

Stub.globals = { Command = Command, ui = ui, ya = ya, Image = Image, fs = fs, cx = cx, th = th, Url = function(s) return s end,
  os = { getenv = function(k) return (case.env or {})[k] end, remove = function() rec("os.remove") return true end },
  io = { open = function(p, m) rec("io.open", p, m) return nil end } }
return Stub
