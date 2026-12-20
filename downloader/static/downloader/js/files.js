import { api } from "./api.js";
import { h, toast } from "./dom.js";

// Avant de lancer le transfert, on vérifie que le fichier est lisible : un fichier supprimé ou
// illisible donnerait sinon un échec muet dans le gestionnaire de téléchargements du navigateur.
// `problem` : élément où afficher la cause de l'échec. Partagé par la page « Télécharger » et la
// liste d'attente.
export async function downloadFile(job, file, problem) {
  problem.hidden = true;
  try {
    await api.checkFile(job.id, file.index);
  } catch (error) {
    problem.textContent = error.detail ? `${error.message} (${error.detail})` : error.message;
    problem.hidden = false;
    toast(error.message, "error");
    return;
  }
  const link = h("a", { href: file.url, download: file.name });
  document.body.append(link);
  link.click();
  link.remove();
}
