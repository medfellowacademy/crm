/** Open the lead's chat in WhatsApp itself. Numbers without a country code are treated as Indian. */
export const whatsappUrl = (lead) => {
  let n = String(lead?.whatsapp || lead?.phone || '').replace(/\D/g, '').replace(/^0+/, '');
  if (n.length === 10) n = `91${n}`;
  return n.length >= 10 ? `https://wa.me/${n}` : null;
};
