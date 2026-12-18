// Mount only on navigation. Django owns form controls, CSRF and approval tokens.
(() => {
  const state = window.wizardState = Vue.observable({step:0, language:0});
  const vuetify = new Vuetify();
  const names = [
    ['Installation','Security','Country','System checks','Summary'],
    ['Instalación','Seguridad','País','Verificación','Resumen'],
    ['Installation','Sécurité','Pays','Vérifications','Résumé']
  ];
  new Vue({
    el:'#wizard-steps', vuetify,
    render(h) {
      return h('nav',{class:'twilight slate-nav'}, names[state.language].map((name,i) => {
        const active = i === state.step;
        return h('button', {
          key:i, class:['tablinks',{active}],
          attrs:{type:'button',id:i===0?'defaultOpen':null,'aria-current':active?'step':null},
          on:{click:()=>selectTab(i)}
        },[h('i',String(i+1)),h('span',name)]);
      }));
    }
  });
  new Vue({
    el:'#wizard-buttons', vuetify,
    render(h) {
      const button = (back, label) => h('v-btn',{
        class:back?'btn-back':'btn-continue',
        props:{outlined:back,depressed:true,dark:!back,color:back?'#395063':'#1565a9',type:'button'},
        on:{click:()=>back?prevTab():nextTab()}
      },label[state.language]);
      return h('div',{class:'wizard-buttons'},[
        state.step>0 && button(true,['←  Back','←  Atrás','←  Retour']),
        state.step<4 && button(false,['Next  →','Siguiente  →','Suivant  →'])
      ]);
    }
  });
})();

// Keep the native field for Django, map changes and server-side validation.
(() => {
  const field = document.getElementById('id_selected_country');
  const countries = JSON.parse(document.getElementById('country-data').textContent);
  const items = Object.values(countries).map(item => ({
    code:item.notation, iso2:item.iso2 || '', name:item.name
  }));
  const normalise = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
  const inputId = 'country-search';
  const ui = new Vue({
    el:'#country-picker',
    data:{value:field.value, query:'', open:false, cursor:0},
    computed:{
      filtered() {
        const lang = window.wizardState.language;
        const q = normalise(this.query);
        const locale = ['en','es','fr'][lang];
        return items.map(o => ({...o,original:o.name,name:lang ? window.surfaceText(o.name) : o.name}))
          .filter(o => [o.name,o.original,o.code,o.iso2].some(value=>normalise(value).includes(q)))
          .sort((a,b) => {
            const exact = o => Number(q !== '' && [o.code,o.iso2].some(code=>normalise(code)===q));
            return exact(b)-exact(a) || a.name.localeCompare(b.name,locale);
          });
      }
    },
    methods:{
      close() { this.query=''; this.open=false; this.cursor=0; },
      choose(option) {
        if (!option) return;
        field.value=option.code;
        field.dispatchEvent(new Event('change',{bubbles:true}));
        this.close();
      },
      key(e) {
        if (e.key==='Escape' && this.open) { e.preventDefault(); this.close(); }
        if (e.key==='Enter') {e.preventDefault(); if(this.open)this.choose(this.filtered[this.cursor]); else this.open=true;}
        if (['ArrowDown','ArrowUp'].includes(e.key)) {
          e.preventDefault();
          const n=this.filtered.length;
          if (this.open && n) this.cursor=(this.cursor+(e.key==='ArrowUp'?-1:1)+n)%n;
          this.open=true;
          this.$nextTick(()=>document.getElementById('region-'+this.cursor)?.scrollIntoView({block:'nearest'}));
        }
      }
    },
    render(h) {
      const lang=window.wizardState.language;
      const selected=items.find(o=>o.code===this.value);
      const hint=['Search countries','Buscar países','Rechercher un pays'][lang];
      return h('div',{class:'region-field'},[
        h('input',{attrs:{id:inputId,role:'combobox',autocomplete:'off',placeholder:hint,
            'aria-autocomplete':'list','aria-controls':'region-options','aria-expanded':String(this.open),
            'aria-activedescendant':this.open && this.filtered.length?'region-'+this.cursor:null},
          domProps:{value:this.open?this.query:(selected?(lang ? window.surfaceText(selected.name) : selected.name):'')},
          on:{click:()=>{this.open=true;},focus:e=>e.target.select(),blur:this.close,keydown:this.key,
              input:e=>{this.query=e.target.value;this.open=true;this.cursor=0;}}}),
        this.open && h('div',{attrs:{id:'region-options',role:'listbox'}},
          this.filtered.length ? this.filtered.map((o,i)=>h('div',{
            key:o.code,attrs:{id:'region-'+i,role:'option','aria-selected':String(o.code===this.value)},
            class:{pointed:this.cursor===i},on:{mousedown:e=>e.preventDefault(),click:()=>this.choose(o)}
          },[h('span',o.code),o.name])) : h('div', ['No matches','Sin resultados','Aucun résultat'][lang]))
      ]);
    }
  });
  field.hidden=true;
  field.required=false;
  document.querySelector('label[for="id_selected_country"]').htmlFor=inputId;
  field.addEventListener('change',()=>{ui.value=field.value;ui.close();});
})();
