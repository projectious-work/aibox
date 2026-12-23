package process

// Refused is why ResolveExecutable does not accept an executable: the
// directory, link or file and what is wrong with it.
type Refused struct{ Path, Reason string }

func (r *Refused) Error() string { return r.Reason + ": " + r.Path }
