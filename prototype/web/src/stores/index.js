import {defineStore} from 'pinia'
export const useStore=defineStore('account',{state:()=>({user:null,sessions:[],subjects:[],drawer:false}),getters:{names:s=>list=>list.map(id=>s.subjects.find(x=>x.id===id)?.name||id).join(' · ')||'综合'}})
