<script setup>
import {ids} from '../api/contracts'
defineProps({items:[String,Array]})
</script><template><details v-if="ids(items).length"><summary>{{ids(items)[0]?.document_id?'教材来源':'示例来源'}} · {{ids(items).length}} 条</summary><p v-for="c in ids(items)"><b>{{c.title}}</b> {{c.chapter}} {{c.grade}} {{c.edition}} {{c.page?'第 '+c.page+(c.end_page>c.page?'–'+c.end_page:'')+' 页':''}} {{c.document_id?'':c.version}}<br>{{c.text}}</p></details></template>
