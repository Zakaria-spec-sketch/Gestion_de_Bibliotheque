const field = document.querySelector('.cover-field');
const picker = field.querySelector('input[type="file"]');
const removeCover = field.querySelector('[name="retirer_couverture"]');
const preview = field.querySelector('img');
const original = preview.getAttribute('src');
let selected;

function updateCover() {
  if (selected) URL.revokeObjectURL(selected);
  const file = picker.files[0];
  const tooBig = file && file.size > 5 * 1024 * 1024;
  picker.setCustomValidity(tooBig ? 'La couverture dépasse 5 Mo.' : '');
  selected = file && !tooBig ? URL.createObjectURL(file) : null;
  const src = removeCover?.checked ? null : selected || original;
  preview.hidden = !src;
  if (src) preview.src = src;
  else preview.removeAttribute('src');
  if (tooBig) picker.reportValidity();
}

picker.addEventListener('change', () => {
  if (removeCover && picker.files.length) removeCover.checked = false;
  updateCover();
});
removeCover?.addEventListener('change', () => {
  if (removeCover.checked) picker.value = '';
  updateCover();
});
preview.addEventListener('error', () => {
  preview.hidden = true;
  if (selected) {
    picker.setCustomValidity('Image illisible. Choisissez une autre couverture.');
    picker.reportValidity();
  }
});
