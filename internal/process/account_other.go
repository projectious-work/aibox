//go:build !darwin

package process

// hostHasAccount is OPC-089 on this computer.
func hostHasAccount(uid uint32) bool { return hostAccounts.hasAccount(uid) }
