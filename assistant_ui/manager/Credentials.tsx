import { useState, useRef } from "react";
import { KeyRound } from "lucide-react";
import { Dialog } from "./Controls";
import type { ManagerState } from "./useManager";

export function Credentials({
  state,
  notice,
}: {
  state: ManagerState;
  notice: (text: string) => void;
}) {
  const { settings, run, inspect } = state;
  const disabled = !!state.busy;
  const [providerKey, setProviderKey] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const keyInput = useRef<HTMLInputElement>(null);
  const credentials = settings.credentials[providerKey];
  async function updateKey(remove = false) {
    const key = keyInput.current?.value || "";
    if (keyInput.current) keyInput.current.value = "";
    setProviderKey("");
    const result = await run(
      "credential",
      { name: providerKey, key, remove },
      "Updating credentials",
    );
    if (result) {
      notice(providerKey + " key " + (remove ? "removed." : "saved."));
      await inspect(false, false);
    }
  }
  return (
    <>
      <section className="card credentials">
        <h2>
          <KeyRound />
          API Credentials
        </h2>
        {Object.entries(settings.credentials).map(([name, key]) => {
          const set = ["Environment", "Windows"].includes(key.source);
          const details = !settings.canStoreKeys || key.source === "Environment";
          const label = details ? "Key details" : set ? "Manage key" : "Set key";
          return (
            <div key={name} className="key-row">
              <span>{name}</span>
              <span title={key.variable} className={set ? "present" : "missing"}>
                <i />
                {set ? "Set" : key.source}
              </span>
              <button
                disabled={disabled}
                aria-label={label + " for " + name}
                onClick={() => {
                  setProviderKey(name);
                  setConfirmRemove(false);
                }}
              >
                {details ? "Details" : set ? "Edit Key" : "Set Key"}
              </button>
            </div>
          );
        })}
      </section>

      {credentials && (
        <Dialog title="API Credentials" close={() => setProviderKey("")}>
          <>
            <strong>
              {providerKey} · {credentials.variable}
            </strong>
            {credentials.source === "Environment" ? (
              <p>
                This key is supplied by your environment. Change the variable and restart Sublime to
                replace it.
              </p>
            ) : !settings.canStoreKeys ? (
              <p>
                Set {credentials.variable} in the environment used to launch Sublime, then restart
                Sublime to use this key.
              </p>
            ) : confirmRemove ? (
              <>
                <p>Remove this {providerKey} key from Windows Credential Manager?</p>
                <button onClick={() => void updateKey(true)}>Confirm removal</button>
              </>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void updateKey();
                }}
              >
                <label>
                  API key
                  <input
                    type="password"
                    autoComplete="new-password"
                    spellCheck={false}
                    required
                    autoFocus
                    ref={keyInput}
                  />
                </label>
                <p>
                  Save this key in Windows Credential Manager for this Windows user. The assistant
                  will use it only for {providerKey}.
                </p>
                <div className="buttons">
                  {credentials.source === "Windows" && (
                    <button type="button" onClick={() => setConfirmRemove(true)}>
                      Remove key
                    </button>
                  )}
                  <button className="primary">Save key</button>
                </div>
              </form>
            )}
          </>
        </Dialog>
      )}
    </>
  );
}
