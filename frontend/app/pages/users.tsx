import { useEffect, useState } from "react";
import { useOutletContext } from "react-router";
import { Alert } from "../components/Alert";
import { useAction } from "../hooks/useAction";
import * as usersService from "../services/users";
import type { Account, Role, User } from "../types/api";

interface RowProps {
  account: Account;
  roles: Role[];
  me: User;
  onSave: (account: Account) => void;
}

function AccountRow({ account, roles, me, onSave }: RowProps) {
  const [draft, setDraft] = useState(account);
  const self = account.username === me.username;

  const toggle = (role: Role, checked: boolean) =>
    setDraft({
      ...draft,
      roles: checked ? [...draft.roles, role] : draft.roles.filter((r) => r !== role),
    });

  return (
    <form
      className="card bg-base-100 card-body gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(draft);
      }}
    >
      <h2 className="card-title break-all">
        {account.username}
        {account.is_superuser && <span className="badge badge-warning">superutilisateur</span>}
      </h2>
      <fieldset className="grid gap-2">
        <input
          type="email"
          className="input w-full"
          aria-label={`E-mail de ${account.username}`}
          value={draft.email}
          onChange={(e) => setDraft({ ...draft, email: e.target.value })}
        />
        <div className="flex flex-wrap gap-4">
          {roles.map((role) => (
            <label key={role} className="label">
              <input
                type="checkbox"
                className="checkbox checkbox-sm"
                checked={draft.roles.includes(role)}
                disabled={self && role === "Admin"}
                onChange={(e) => toggle(role, e.target.checked)}
              />
              {role}
            </label>
          ))}
          <label className="label">
            <input
              type="checkbox"
              className="toggle toggle-sm"
              checked={draft.is_active}
              disabled={self}
              onChange={(e) => setDraft({ ...draft, is_active: e.target.checked })}
            />
            Actif
          </label>
        </div>
        <button className="btn btn-primary btn-sm justify-self-start">Enregistrer</button>
      </fieldset>
    </form>
  );
}

export default function Users() {
  const me = useOutletContext<User>();
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [saved, setSaved] = useState("");
  const { error, run } = useAction();

  useEffect(() => {
    run(async () => {
      const data = await usersService.list();
      setRoles(data.roles);
      setAccounts(data.users);
    });
  }, []);

  const save = ({ id, email, is_active, roles }: Account) => {
    setSaved("");
    run(async () => {
      const updated = await usersService.update(id, { email, is_active, roles });
      setAccounts((list) => list.map((a) => (a.id === id ? updated : a)));
      setSaved(`Compte « ${updated.username} » enregistré.`);
    });
  };

  return (
    <>
      <Alert text={error} />
      <Alert kind="alert-success" text={saved} />
      {accounts.map((account) => (
        <AccountRow key={account.id} account={account} roles={roles} me={me} onSave={save} />
      ))}
    </>
  );
}
