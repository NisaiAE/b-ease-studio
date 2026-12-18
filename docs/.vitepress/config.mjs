import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createMarkdownRenderer, defineConfig } from 'vitepress'

const root = fileURLToPath(new URL('../../', import.meta.url))
const base = '/b-ease-studio/'
const imagePrefixes = [
  'Files/', 'docs/Files/',
  'https://raw.githubusercontent.com/NisaiAE/b-ease-studio/main/docs/Files/'
]
const images = new Set([
  'header-off.png', 'header-on.png', 'graph-sidebar.png', 'graph-undocked.png',
  'overview-preview.png', 'curve-editor-preview.png', 'apply-graph-preview.png',
  'apply-dopesheet-preview.png', 'themes-preview.png'
])

function readSource(file) {
  const path = join(root, file)
  if (realpathSync(path) !== path) throw new Error(`Unexpected symlink: ${file}`)
  return readFileSync(path)
}

// Only the two guides and the screenshots they actually use enter the source tree.
const cache = join(root, 'docs/.vitepress/cache')
mkdirSync(cache, { recursive: true })
const srcDir = mkdtempSync(join(cache, 'manual-'))
process.once('exit', () => rmSync(srcDir, { recursive: true, force: true }))
mkdirSync(join(srcDir, 'en'))
mkdirSync(join(srcDir, 'Files'))

const dimensions = new Map()
function localImage(token, relativePath) {
  const url = token.attrGet('src')
  const prefix = imagePrefixes.find(path => url.startsWith(path))
  const name = prefix && url.slice(prefix.length)
  if (!images.has(name)) throw new Error(`Unexpected manual image: ${url}`)
  if (!dimensions.has(name)) {
    const png = readSource(`docs/Files/${name}`)
    writeFileSync(join(srcDir, 'Files', name), png)
    dimensions.set(name, [png.readUInt32BE(16), png.readUInt32BE(20)])
  }
  const [width, height] = dimensions.get(name)
  token.attrSet('src', `${relativePath === 'index.md' ? '.' : '..'}/Files/${name}`)
  token.attrSet('width', String(width))
  token.attrSet('height', String(height))
}

const markdown = {
  headers: true,
  html: false,
  config(md) {
    const renderImage = md.renderer.rules.image
    md.renderer.rules.image = (tokens, index, options, env, self) => {
      localImage(tokens[index], env.relativePath)
      return renderImage(tokens, index, options, env, self)
    }
  }
}

function sidebarItems(headers, path) {
  return headers.map(({ title, slug, children }) => ({
    text: title,
    link: path + '#' + encodeURIComponent(slug),
    ...(children.length && { items: sidebarItems(children, path) })
  }))
}

function stageGuide(md, file, path) {
  const source = readSource(file).toString('utf8').replaceAll('\r\n', '\n')
  if (/<!--\s*@include:|<<</.test(source)) throw new Error(`File inclusion in ${file}`)
  // Only skip the language links immediately under the title.
  const links = /^(# [^\n]+\n\n)[^\n]*\[(?:日本語|English)\]\([^)]+\) \/ \[(?:English|Japanese)\]\([^)]+\)[ \t]*\n\n/
  const content = source.replace(links, '$1')
  const relativePath = path.slice(1) + 'index.md'
  const env = { relativePath }
  md.render(content, env)
  writeFileSync(join(srcDir, relativePath), content)
  return [{ items: sidebarItems(env.headers, path) }]
}

const styles = `
  .VPNavBar .content-body > :is(.VPNavBarMenu, .VPNavBarAppearance, .VPNavBarSocialLinks) {
    display: flex;
    align-items: center;
  }
  .VPNavBar .content-body > :is(.VPNavBarExtra, .VPNavBarHamburger) { display: none }
  @media (max-width: 440px) {
    .VPNavBar .wrapper { padding-inline: 12px }
    .VPNavBar .VPNavBarMenuLink { padding-inline: 6px }
    .VPNavBar .content-body > :is(.VPNavBarAppearance, .VPNavBarSocialLinks)::before { display: none }
  }
  .VPNavBar .VPNavBarMenuLink.active { font-weight: 700; text-decoration: underline; text-underline-offset: 5px }
  .VPSidebar .VPSidebarItem.level-1 > .item .text { font-weight: 600; font-size: 15px }
  .VPDoc .content-container { max-width: 48rem }
  .VPDoc .vp-doc { font-size: clamp(1rem, .95rem + .2vw, 1.0625rem); overflow-wrap: anywhere }
  .VPDoc .vp-doc :is(p, li) { line-height: 1.85 }
  .VPDoc .vp-doc :is(th, td) { font-size: .9375rem; line-height: 1.65 }
  .VPDoc .vp-doc img { max-width: 100%; height: auto; margin-inline: auto }
  .VPDoc .vp-doc table:has(img) { display: table; table-layout: fixed; width: 100% }
  .VPDoc .vp-doc table:has(img) :is(th, td) { padding: clamp(5px, 1vw, 10px) }
`

export default defineConfig(async () => {
  const md = await createMarkdownRenderer(srcDir, markdown, base)
  const japanese = existsSync(join(root, 'docs/user-guide.ja.md'))
    ? 'docs/user-guide.ja.md'
    : 'README.ja.md'
  return {
    srcDir,
    base,
    title: 'B-Ease Studio 2',
    lang: 'ja',
    description: 'B-Ease Studio 2 マニュアル',
    appearance: true,
    markdown,
    vite: {
      publicDir: false,
      resolve: { alias: { '@theme/index': 'vitepress/theme-without-fonts' } },
      build: { assetsInlineLimit: 0 }
    },
    head: [
      ['style', {}, styles],
      // The default theme only closes the mobile sidebar on full route changes.
      ['script', {}, `document.addEventListener('click', event => {
        if (event.target.closest('.VPSidebar.open a[href*="#"]')) {
          document.querySelector('.VPBackdrop')?.click()
        }
      }, true)`]
    ],
    themeConfig: {
      nav: [{ text: '日本語', link: '/' }, { text: 'English', link: '/en/' }],
      socialLinks: [{
        icon: 'github',
        link: 'https://github.com/NisaiAE/b-ease-studio',
        ariaLabel: 'B-Ease Studio 2 (GitHub)'
      }],
      aside: false,
      outline: false,
      docFooter: { prev: false, next: false }
    },
    locales: {
      root: {
        themeConfig: {
          siteTitle: 'マニュアル',
          darkModeSwitchTitle: 'ダークモードに切り替え',
          lightModeSwitchTitle: 'ライトモードに切り替え',
          sidebarMenuLabel: '目次',
          returnToTopLabel: 'ページ上部へ',
          skipToContentLabel: '本文へ移動',
          sidebar: stageGuide(md, japanese, '/')
        }
      },
      en: {
        lang: 'en',
        description: 'B-Ease Studio 2 Manual',
        themeConfig: {
          siteTitle: 'Manual',
          sidebarMenuLabel: 'Contents',
          sidebar: stageGuide(md, 'Nisai_B-Ease_Studio_2/README.md', '/en/')
        }
      }
    }
  }
})
