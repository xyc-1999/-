<script setup>
defineProps({data:Object,role:String,subjects:Array,edit:Boolean})
</script>
<template>
<label v-if="!edit">账号<input required pattern="[A-Za-z0-9_.\-]{3,64}" title="3–64 位字母、数字、下划线、点或短横线" v-model.trim="data.username" placeholder="至少 3 位，使用字母或数字"></label>
<label>姓名<input required maxlength="100" v-model.trim="data.display_name"></label>
<label v-if="role!=='admin'">{{role==='student'?'学号':'教师工号'}}<input :required="!edit" maxlength="64" v-model.trim="data.number"></label>
<label v-if="role==='student'">班级（选填）<input maxlength="80" v-model.trim="data.class_name" placeholder="例如 七年级一班"></label>
<fieldset v-if="role==='teacher'"><legend>任教学科（可多选）</legend>
<label v-for="s in subjects" :key="s.id"><input type="checkbox" v-model="data.subjects" :value="s.id">{{s.name}}</label>
</fieldset>
</template>
<style scoped>
label{display:block;margin:10px 0;font-size:14px}input:not([type=checkbox]){display:block;width:100%;padding:10px;border:1px solid #deddea;border-radius:9px;margin-top:4px}fieldset{border:1px solid #deddea;border-radius:10px;margin:12px 0}fieldset label{display:inline-flex;margin:4px 10px 4px 0}
</style>