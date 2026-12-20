" aibox default vim configuration (workspace/preview, workspace-preview@v3 PV-090 to PV-098).
" Sourced from /etc/vim/vimrc.local by a managed block; a user ~/.vimrc is read afterwards and wins.
set nocompatible
let mapleader=" "

set number relativenumber
set tabstop=4 shiftwidth=4 expandtab smartindent
set undofile undodir=~/.vim/undo
set noswapfile
set colorcolumn=88
set scrolloff=8
set signcolumn=yes
set cursorline
set wildmenu wildmode=longest:full,full
set incsearch hlsearch ignorecase smartcase
set backspace=indent,eol,start
set nowrap nolinebreak
set sidescroll=1
set sidescrolloff=4
set mouse=a
silent! set ttymouse=sgr
silent! set t_u7=
silent! set t_RV=
set laststatus=2
set ruler showcmd
set ttimeout
set ttimeoutlen=100
if has('termguicolors')
  set termguicolors
endif

" Filetype-specific indentation
autocmd FileType yaml,json,kdl,html,css,javascript setlocal tabstop=2 shiftwidth=2
autocmd FileType markdown setlocal nowrap nolinebreak
autocmd VimEnter * redraw!

" Use ripgrep if available
if executable('rg')
  set grepprg=rg\ --vimgrep\ --smart-case
endif

" Netrw settings
let g:netrw_liststyle=3
let g:netrw_banner=0
let g:netrw_winsize=25

" The background follows the theme of workspace-theme@v1 (PV-097): the member effectiveMode of
" generated/current/theme/selection.json when it is light or dark, otherwise dark. No colour scheme is applied.
let s:config_home = empty($XDG_CONFIG_HOME) ? $HOME . '/.config' : $XDG_CONFIG_HOME
let s:aibox_bg = 'dark'
try
  let s:selection = json_decode(join(readfile(s:config_home . '/aibox/generated/current/theme/selection.json'), "\n"))
  if type(s:selection) == v:t_dict && has_key(s:selection, 'effectiveMode')
        \ && type(s:selection.effectiveMode) == v:t_string && index(['light', 'dark'], s:selection.effectiveMode) >= 0
    let s:aibox_bg = s:selection.effectiveMode
  endif
catch
endtry
let &background = s:aibox_bg
unlet! s:selection s:config_home s:aibox_bg

" Alt/Option word movement keeps INSERT mode: terminals send Alt+x as ESC x, so the letters a to z and A to Z are
" registered as <M-letter> key codes (punctuation is skipped on purpose, so that Esc followed by : still works).
if !has('gui_running')
  for s:c in split('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ', '\zs')
    execute "set <M-" . s:c . ">=\<Esc>" . s:c
  endfor
  unlet! s:c
endif

inoremap <A-Left>  <C-o>b
inoremap <A-Right> <C-o>e<Right>
nnoremap <A-Left>  b
nnoremap <A-Right> e
vnoremap <A-Left>  b
vnoremap <A-Right> e
onoremap <A-Left>  b
onoremap <A-Right> e
cnoremap <A-Left>  <C-Left>
cnoremap <A-Right> <C-Right>
inoremap <M-b>     <C-o>b
inoremap <M-f>     <C-o>e<Right>
nnoremap <M-b>     b
nnoremap <M-f>     e
vnoremap <M-b>     b
vnoremap <M-f>     e
onoremap <M-b>     b
onoremap <M-f>     e
cnoremap <M-b>     <C-Left>
cnoremap <M-f>     <C-Right>

" Shift-Alt+Left / Shift-Alt+Right extend a selection by one word.
inoremap <S-A-Left>  <Esc>vb
inoremap <S-A-Right> <Esc>ve
nnoremap <S-A-Left>  vb
nnoremap <S-A-Right> ve
vnoremap <S-A-Left>  b
vnoremap <S-A-Right> e
inoremap <M-B>       <Esc>vb
inoremap <M-F>       <Esc>ve
nnoremap <M-B>       vb
nnoremap <M-F>       ve
vnoremap <M-B>       b
vnoremap <M-F>       e

" Smart Home/End: insert-mode Home goes to the first non-blank, then to column 0.
inoremap <expr> <Home> col('.') == match(getline('.'), '\S') + 1 ? "\<C-o>0" : "\<C-o>^"
nnoremap <Home> ^
nnoremap <End>  $
vnoremap <Home> ^
vnoremap <End>  $

" Copy yanks to the host clipboard through aibox-copy (tmux buffer, else OSC 52). The yank always happens first and
" stays in the register when aibox-copy fails; exit 3 (payload too large) shows one warning line, every other
" failure is silent. Paste from the host uses the terminal's paste shortcut.
function! s:AiboxCopyRegister() abort
  if !executable('aibox-copy')
    return
  endif
  let l:register = empty(v:register) ? '"' : v:register
  call system('aibox-copy', getreg(l:register))
  if v:shell_error == 3
    echohl WarningMsg | echo 'aibox-copy: payload too large, not copied to the host clipboard' | echohl None
  endif
endfunction
xnoremap <silent> y y:<C-u>call <SID>AiboxCopyRegister()<CR>
nnoremap <silent> yy yy:call <SID>AiboxCopyRegister()<CR>
nnoremap <silent> Y Y:call <SID>AiboxCopyRegister()<CR>
xnoremap <silent> <leader>y y:<C-u>call <SID>AiboxCopyRegister()<CR>
nnoremap <silent> <leader>Y yy:call <SID>AiboxCopyRegister()<CR>

syntax on
filetype plugin indent on
