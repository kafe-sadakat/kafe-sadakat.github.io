// Abonelik servisi (cafe-loyalty-billing) yayına alınınca adresini buraya yazın,
// ör. "https://hesap.<alan-adiniz>". Boşken plan düğmeleri e-postayla ön kayda gider.
var BILLING_URL = "";

(function () {
  var nav = document.getElementById("ust");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("scrolled", window.scrollY > 8); };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
  }
  if (!BILLING_URL) return;
  var base = BILLING_URL.replace(/\/$/, "");
  document.querySelectorAll("[data-plan]").forEach(function (link) {
    link.href = base + "/kayit?plan=" + encodeURIComponent(link.getAttribute("data-plan"));
    link.textContent = "14 gün ücretsiz dene";
  });
})();
