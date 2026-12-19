# aibox workspace/theme: shell init for login shells (workspace-theme@v1 TH-103).
# The path of the init is written by install.sh. The init acts only in an interactive bash with a terminal.
if [ -r "@INIT@" ]; then
  . "@INIT@"
fi
