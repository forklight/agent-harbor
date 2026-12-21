// Serves the product site and sends visitors of the old host to the new one.
const OLD_HOST = 'harbor.stillmatrix.com';
const NEW_ORIGIN = 'https://harbor.stillmatrix.dev';

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.hostname === OLD_HOST) {
      return Response.redirect(NEW_ORIGIN + url.pathname + url.search, 301);
    }
    return env.ASSETS.fetch(request);
  }
};
