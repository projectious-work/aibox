package process

// Refused is why ResolveExecutable does not accept an executable: the
// directory, link or file and what is wrong with it.
type Refused struct {
	Path, Reason string
	// Err is what the system answered, where the refusal comes from it.
	Err error
}

func (r *Refused) Error() string { return r.Reason + ": " + r.Path }

func (r *Refused) Unwrap() error { return r.Err }
